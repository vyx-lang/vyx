"""Build a multi-module device project with a shared static source dependency."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def verify(root, compiler, env, hardware=False):
    manifest = root / "Vyx.toml"
    config = """[project]
name = "device"
default = "web"
[targets.math]
kind = "static"
sources = ["math.vyx", "adjust.c"]
[targets.web]
kind = "wasm"
sources = ["device.vyx"]
deps = ["math"]
[targets.gpu]
kind = "nvptx"
sources = ["device.vyx"]
deps = ["math"]
kernels = ["_ZN6device6kernelEPi"]
"""
    manifest.write_text(config)
    (root / "math.vyx").write_text('module math; extern "C" { fn adjust(x:i32)->i32; } '
                                   'pub fn plus(x:i32)->i32 {return adjust(x);}')
    (root / "adjust.c").write_text("int adjust(int x) {return x+1;}")
    (root / "device.vyx").write_text("module device; use math; pub fn kernel(p:*i32)->void {"
                                     "ptr_write(p, plus(40)+(sizeof::<usize>() as i32));}")

    def build(*args, success=True):
        result = subprocess.run([compiler, "build", *args], cwd=root, env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if (result.returncode == 0) != success:
            raise AssertionError(result.stdout)
        return result.stdout

    def product(key, *args):
        build("--target", key, "--artifact-file", "artifact", *args)
        return Path((root / "artifact").read_text().strip())

    # An installed launcher may point at a tool not present on the host.
    # Native and freestanding static builds must ignore this unused linker,
    # while a real Wasm link must diagnose an explicitly invalid override.
    previous_wasm_ld = env.get("VYX_WASM_LD")
    env["VYX_WASM_LD"] = str(root / "missing-wasm-ld")
    try:
        native = product("math")
        assert native.is_file()
        wasm_archive = product("math", "--triplet", "wasm32-unknown-unknown")
        assert wasm_archive.read_bytes()[:8] == b"!<arch>\n"
        assert "target tool not found" in build("--target", "web", success=False)
    finally:
        if previous_wasm_ld is None:
            env.pop("VYX_WASM_LD")
        else:
            env["VYX_WASM_LD"] = previous_wasm_ld

    web = product("web")
    assert web.suffix == ".wasm" and web.read_bytes()[:8] == b"\0asm\1\0\0\0"
    engine = shutil.which("node")
    if engine:
        subprocess.run([engine, "-e", """
const bytes = require('fs').readFileSync(process.argv[1]);
const api = new WebAssembly.Instance(new WebAssembly.Module(bytes)).exports;
api._ZN6device6kernelEPi(0);
if (new Int32Array(api.memory.buffer)[0] !== 45) process.exit(1);
""", web], check=True)
    gpu = product("gpu", "--target-cpu", "sm_75")
    ptx = gpu.read_text()
    bundle = gpu.with_suffix(".ptx.h")
    assert (gpu.parent / "vyx_cuda.h").is_file()
    assert (gpu.parent / "vyx_cuda_tma.h").is_file()
    assert "vyx_gpu_k0_launch" in bundle.read_text()
    bundle.unlink()
    assert product("gpu", "--target-cpu", "sm_75") == gpu and bundle.is_file()
    client = root / "gpu-client.c"
    client.write_text('''#include "gpu.ptx.h"
int main(void) {
    vyx_cuda_module m;
    int status = vyx_gpu_open(&m, 0);
    if (status == -1 || status == 100) return 77;
    if (status) return 1;
    uint64_t device;
    uint32_t result = 0;
    vyx_cuda_dim3 one = {1, 1, 1};
    status = vyx_cuda_alloc(&m, &device, sizeof(result));
    if (!status) {
        status = vyx_gpu_launch__ZN6device6kernelEPi(&m, one, one, 0, device);
        if (!status) status = vyx_cuda_download(&m, &result, device, sizeof(result));
        if (vyx_cuda_free(&m, device)) return 2;
    }
    if (vyx_cuda_close(&m)) return 3;
    return status || result != 49;
}
''')
    host_exe = root / ("gpu-client.exe" if os.name == "nt" else "gpu-client")
    subprocess.run([env.get("VYX_CLANG", "clang"), "-std=c11", "-I", gpu.parent, client,
                    *(["-ldl"] if sys.platform.startswith("linux") else []), "-o", host_exe],
                   env=env, check=True)
    if hardware:
        status = subprocess.run([host_exe], env=env).returncode
        assert status in (0, 77), f"PTX host launcher returned {status}"
    assert gpu.suffix == ".ptx" and ".target sm_75" in ptx and ".address_size 64" in ptx
    assert re.search(r"\.visible\s+\.entry\s+_ZN6device6kernelEPi\(", ptx)
    assert not re.search(r"\.extern\s+\.func[^;]*\badjust\b", ptx)
    asm = shutil.which("ptxas")
    if asm:
        subprocess.run([asm, "-arch=sm_75", gpu, "-o", root / "gpu.cubin"], check=True)
    assert product("math", "--triplet", "wasm32-unknown-unknown").read_bytes()[:8] == b"!<arch>\n"
    build("--target", "web", "--target", "gpu")
    manifest.write_text(config.replace('kind = "wasm"', 'kind = "wasm"\nexports = ["_ZN6device6kernelEPi"]'))
    selected_web = product("web")
    if engine:
        subprocess.run([engine, "-e", """
const mod = new WebAssembly.Module(require('fs').readFileSync(process.argv[1]));
const exports_ = WebAssembly.Module.exports(mod).filter(e => e.kind === 'function');
if (exports_.length !== 1 || exports_[0].name !== '_ZN6device6kernelEPi') process.exit(1);
""", selected_web], check=True)
    assert "requires a WebAssembly target" in build("--target", "web", "--triplet",
                                                   "aarch64-unknown-linux-gnu", success=False)
    manifest.write_text(config.replace("_ZN6device6kernelEPi", "missing_kernel"))
    assert "missing_kernel" in build("--target", "gpu", success=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("compiler", "cmake", "ninja"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--hardware", action="store_true")
    args = parser.parse_args()
    env = dict(os.environ, VYX_PYTHON=str(Path(tempfile.gettempdir()) / "vyx-unavailable-python"), VYX_CMAKE=args.cmake, VYX_NINJA=args.ninja)
    with tempfile.TemporaryDirectory(prefix="vyx devices ") as tmp:
        verify(Path(tmp), Path(args.compiler).resolve(strict=True), env, args.hardware)
