"""One host builds real, isolated CPU/Wasm/PTX backends; never runs a GPU."""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


def verify(args, root):
    env = dict(os.environ, VYX_CLANG=str(args.clang), VYX_CMAKE=str(args.cmake),
               VYX_NINJA=str(args.ninja), VYX_STDLIB=str(Path(__file__).resolve().parents[1] / "stdlib"))
    host = subprocess.check_output([args.clang, "-print-target-triple"], text=True, env=env).strip()
    linux = "x86_64-unknown-linux-gnu"
    apple = "arm64-apple-darwin"
    wasm = "wasm32-unknown-unknown"
    gpu = "nvptx64-nvidia-cuda"
    config = """[project]
name = "matrix"
default = "app"
[targets.app]
sources = ["app.vyx"]
deps = ["provider"]
[targets.app.systems.android]
sources = ["android.vyx"]
[targets.provider]
kind = "shared"
sources = ["provider.vyx"]
[targets.probe]
kind = "object"
sources = ["probe.vyx"]
[targets.probe.systems.macos]
sources = ["apple.vyx"]
[targets.native]
kind = "static"
sources = ["native.c"]
[targets.web]
kind = "wasm"
sources = ["web.vyx"]
exports = ["answer"]
[targets.gpu]
kind = "nvptx"
sources = ["gpu.vyx"]
kernels = ["_ZN3gpu6kernelEPi"]
[targets.parallel_app]
sources = ["parallel_app.vyx"]
deps = ["tasks", "sync"]
[dependencies]
tasks = "std:tasks"
sync = "std:sync"
[platforms."nvptx64-nvidia-cuda"]
cpu = "sm_75"
"""
    config += f'[platforms."{linux}"]\nclang = {json.dumps(args.clang.as_posix())}\n'
    config += f'archiver = {json.dumps(args.ar.as_posix())}\n'
    config += 'toolchain_args = ["-DVYX_MATRIX_LINUX=1"]\n'
    android = {}
    if args.ndk:
        host_name = platform.system().lower() + "-x86_64"
        exe = ".exe" if os.name == "nt" else ""
        ndk = args.ndk / "toolchains/llvm/prebuilt" / host_name / "bin"
        if (ndk / ("clang" + exe)).is_file():
            config += '[systems.android]\n'
            for field, name in (("clang", "clang"), ("clangxx", "clang++"), ("archiver", "llvm-ar"), ("nm", "llvm-nm")):
                config += f'{field} = {json.dumps((ndk / (name + exe)).as_posix())}\n'
            android = {"aarch64-linux-android24": 183, "armv7a-linux-androideabi24": 40,
                       "x86_64-linux-android24": 62, "i686-linux-android24": 3}
    (root / "Vyx.toml").write_text(config, encoding="utf-8")
    (root / "app.vyx").write_text("module app; use provider; fn main()->i32{return answer();}", encoding="utf-8")
    (root / "android.vyx").write_text("module app; @[platform(android)] fn api()->i32 {return 24;} fn api_check()->i32{return api();}", encoding="utf-8")
    (root / "provider.vyx").write_text("module provider; pub fn answer()->i32{return 42;}", encoding="utf-8")
    (root / "probe.vyx").write_text("module probe; pub fn pointer_bytes()->usize{return sizeof::<rawptr>();}", encoding="utf-8")
    (root / "apple.vyx").write_text("module probe; @[platform(macos)] fn apple_api()->i32{return 1;} pub fn apple_check()->i32{return apple_api();}", encoding="utf-8")
    (root / "native.c").write_text("#ifndef VYX_MATRIX_LINUX\n#error missing platform flag\n#endif\nint native(void){return 42;}\n", encoding="utf-8")
    (root / "web.vyx").write_text('module web; export "C" { fn answer()->i32 {return 42;} }', encoding="utf-8")
    (root / "gpu.vyx").write_text("module gpu; pub fn kernel(p:*i32)->void {ptr_write(p,42);}", encoding="utf-8")
    (root / "parallel_app.vyx").write_text("module parallel_app; use std.tasks; use std.sync; parallel async fn answer()->i32 {await delay(1);return 42;} fn main()->i32{return await answer();}", encoding="utf-8")

    def run(*options, ok=True):
        completed = subprocess.run([args.compiler, "build", "-j2", *options], cwd=root,
                                   env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert (completed.returncode == 0) == ok, completed.stdout
        return completed.stdout

    def read_receipt(path, selected, export=None):
        doc = json.loads((root / path).read_text(encoding="utf-8"))
        assert doc["schema"] == 1 and doc["project"] == "matrix" and doc["host"] == host, doc
        records = {(r["target"], r["requested_triplet"]): r for r in doc["artifacts"]}
        assert set(records) == set(selected) and len(records) == len(doc["artifacts"]), records
        for key, item in records.items():
            assert item["triplet"] and item["system"] and item["kind"]
            files = item["files"]
            assert [f["path"] for f in files if f["role"] == "primary"] == [item["primary"]]
            for file in files:
                product = Path(file["path"])
                content = product.read_bytes()
                assert len(content) == file["size"] and hashlib.sha256(content).hexdigest() == file["sha256"]
                if export:
                    assert product.parent == (root / export / key[1] / key[0]).resolve(), product
                    assert Path(file["build_path"]).read_bytes() == content
        return records

    pairs = [("app", host), ("probe", linux), ("native", linux), ("probe", apple), ("web", wasm), ("gpu", gpu)]
    pairs += [("app", triple) for triple in android]
    # A Windows host with the WoW64 SDK can also run a genuinely different
    # ABI, including the cross-built parallel provider and SafeSEH runtime.
    win32 = "i686-pc-windows-msvc"
    test_win32 = False
    if host.startswith("x86_64-") and "windows-msvc" in host:
        probe = subprocess.run([args.clang, "--target=" + win32, "-x", "c", "-", "-o", root / "win32-sdk.exe"],
                               input="int main(void){return 0;}", text=True, env=env, capture_output=True)
        test_win32 = probe.returncode == 0
        if test_win32:
            pairs.append(("parallel_app", win32))
    selection = []
    for target, triple in pairs:
        selection += ["--backend", target + "@" + ("host" if triple == host and target == "app" else triple)]
    run(*selection, "--artifact-manifest", "matrix.json", "--output-dir", "export products")
    products = read_receipt("matrix.json", pairs, "export products")
    host_app = Path(products["app", host]["primary"])
    assert any(a["role"] == "shared-dependency" for a in products["app", host]["files"])
    assert subprocess.run([host_app], cwd=host_app.parent, env=env).returncode == 42
    if test_win32:
        item = products["parallel_app", win32]
        program = Path(item["primary"])
        image = program.read_bytes()
        pe = struct.unpack_from("<I", image, 0x3c)[0]
        assert image[pe:pe+6] == b"PE\0\0\x4c\x01"
        assert {Path(f["path"]).name for f in item["files"] if f["role"] == "runtime"} >= {"vyx_parallel.dll", "vyx_parallel.lib"}
        assert subprocess.run([program], cwd=program.parent, env=env).returncode == 42
    elf = Path(products["probe", linux]["primary"]).read_bytes()
    assert elf[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<HH", elf, 16) == (1, 62)
    archive = Path(products["native", linux]["primary"]).read_bytes()
    assert archive.startswith(b"!<arch>\n") and b"\x7fELF" in archive
    macho = Path(products["probe", apple]["primary"]).read_bytes()
    assert struct.unpack_from("<II", macho) == (0xfeedfacf, 0x0100000c)
    web = Path(products["web", wasm]["primary"])
    assert web.read_bytes()[:8] == b"\0asm\1\0\0\0"
    if node := shutil.which("node"):
        subprocess.run([node, "-e", "const m=new WebAssembly.Module(require('fs').readFileSync(process.argv[1]));"
                        "if(new WebAssembly.Instance(m).exports.answer()!==42)process.exit(1)", web], check=True)
    ptx = Path(products["gpu", gpu]["primary"]).read_text(encoding="utf-8")
    assert ".target sm_75" in ptx and ".address_size 64" in ptx and ".entry _ZN3gpu6kernelEPi" in ptx
    assert {Path(f["path"]).name for f in products["gpu", gpu]["files"]} == {"gpu.ptx", "gpu.ptx.h", "vyx_cuda.h", "vyx_cuda_tma.h"}
    for triple, machine in android.items():
        item = products["app", triple]
        for file in item["files"]:
            if file["role"] not in ("primary", "shared-dependency"):
                continue
            header = Path(file["path"]).read_bytes()[:20]
            assert header[:4] == b"\x7fELF" and int.from_bytes(header[18:20], "little") == machine

    # A cartesian matrix is appropriate when the target can run across ABIs.
    run("--target", "probe", "--triplet", linux, "--triplet", apple, "--artifact-manifest", "repeated.json")
    read_receipt("repeated.json", [("probe", linux), ("probe", apple)])
    run("--target", "probe", "--triplet", linux, "--artifact-file", "single.txt")
    assert Path((root / "single.txt").read_text().strip()).is_file()
    run("--backend", "probe@" + linux, "--backend", "probe@" + linux, "--artifact-manifest", "duplicate.json")
    read_receipt("duplicate.json", [("probe", linux)])
    run("--target", "probe", "--triplet", linux, "--triplet", apple)
    read_receipt(".vyx/build/artifacts.json", [("probe", linux), ("probe", apple)])
    assert "requires a WebAssembly target" in run("--backend", "app@host", "--backend", "web@host",
        "--artifact-manifest", "failed.json", "--output-dir", "failed", ok=False)
    assert not (root / "failed.json").exists() and not (root / "failed").exists()
    assert "requires exactly one" in run("--target", "probe", "--triplet", linux, "--triplet", apple,
                                           "--artifact-file", "bad.txt", ok=False)
    assert "require one ABI" in run("--target", "probe", "--triplet", linux, "--triplet", apple,
                                     "--target-cpu", "generic", ok=False)
    assert "--backend already selects" in run("--backend", "app@host", "--target", "app", ok=False)
    assert "receipt would overwrite" in run("--backend", "probe@" + linux,
        "--artifact-manifest", str(Path(products["probe", linux]["primary"])),
        "--output-dir", "export products", ok=False)
    print(f"Verified {len(products)} backend products, architecture, hashes, companions and failure handling.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("compiler", "clang", "ar", "cmake", "ninja"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--ndk", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx matrix ") as temp:
        verify(args, Path(temp))
