"""Real native device project link/receipt regression (no CUDA execution)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from project_targets import verify as verify_device


def advanced(root, compiler, env, ptxas):
    manifest = root / "Vyx.toml"
    source = """[project]
name = "native-device"
default = "web"
[targets.math]
kind = "static"
sources = ["math.vyx", "adjust.c"]
[targets.web]
kind = "wasm"
sources = ["web.vyx"]
deps = ["math"]
exports = ["answer"]
[targets.empty]
kind = "wasm"
sources = ["empty.vyx"]
exports = []
deps = ["math"]
[targets.gpu]
kind = "nvptx"
sources = ["gpu.vyx"]
deps = ["math"]
kernels = ["_ZN3gpu6kernelEPi"]
[platforms."nvptx64-nvidia-cuda"]
cpu = "sm_75"
"""
    if ptxas:
        source += 'ptxas = ' + json.dumps(Path(ptxas).as_posix()) + '\nptxas_args = ["-v"]\n'
    manifest.write_text(source, encoding="utf-8")
    (root / "math.vyx").write_text('module math; extern "C" { fn adjust(x:i32)->i32; } '
                                   'pub fn plus(x:i32)->i32 {return adjust(x);}', encoding="utf-8")
    (root / "adjust.c").write_text('int adjust(int x){return x+1;}', encoding="utf-8")
    (root / "web.vyx").write_text('module web; use math; export "C" { fn answer()->i32 {return plus(41);} }',
                                   encoding="utf-8")
    (root / "empty.vyx").write_text('module empty; use math; export "C" {fn hidden()->i32{return plus(41);}}', encoding="utf-8")
    (root / "gpu.vyx").write_text('module gpu; use math; pub fn kernel(p:*i32)->void {ptr_write(p,plus(41));}',
                                   encoding="utf-8")

    def build(*args, ok=True):
        run = subprocess.run([str(compiler), "build", "--verbose", "-j2", *args], cwd=root, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)
        assert (run.returncode == 0) == ok, run.stdout
        assert "CMake Error" not in run.stdout and "ninja:" not in run.stdout, run.stdout
        return run.stdout

    def receipt():
        data = json.loads((root / "products.json").read_text(encoding="utf-8"))
        assert data["schema"] == 1
        records = {record["target"]: record for record in data["artifacts"]}
        assert len(records) == len(data["artifacts"])
        for rec in records.values():
            for file in rec["files"]:
                path = Path(file["path"])
                content = path.read_bytes()
                assert file["sha256"] == hashlib.sha256(content).hexdigest()
                assert file["size"] == len(content)
                assert content == Path(file["build_path"]).read_bytes()
        return records

    def build_all():
        return build("--target", "web", "--target", "empty", "--target", "gpu",
                     "--artifact-manifest", "products.json", "--output-dir", "dist")

    build_all()
    records = receipt()
    assert set(records) == {"web", "empty", "gpu"}
    gpu = records["gpu"]
    gpu_files = {Path(f["path"]).name: f for f in gpu["files"]}
    expected = {"gpu.ptx", "gpu.ptx.h", "vyx_cuda.h", "vyx_cuda_tma.h"}
    if ptxas:
        expected.add("gpu.cubin")
    assert set(gpu_files) == expected, gpu_files
    primary = Path(gpu_files["gpu.ptx"]["build_path"])
    assert ".target sm_75" in primary.read_text(encoding="utf-8")
    assert ".entry _ZN3gpu6kernelEPi" in primary.read_text(encoding="utf-8")
    header = Path(gpu_files["gpu.ptx.h"]["build_path"])
    assert "vyx_gpu_k0_launch" in header.read_text(encoding="utf-8")
    if ptxas:
        # CUBIN follows actual ELF machine format, not renamed PTX.
        cubin = Path(gpu_files["gpu.cubin"]["build_path"]).read_bytes()
        assert cubin[:4] == b"\x7fELF" and int.from_bytes(cubin[18:20], "little") == 190
    web = records["web"]
    web_path = next(Path(f["build_path"]) for f in web["files"] if f["role"] == "primary")
    empty = next(Path(f["build_path"]) for f in records["empty"]["files"] if f["role"] == "primary")
    assert web_path.read_bytes()[:8] == b"\0asm\1\0\0\0"
    assert empty.read_bytes()[:8] == b"\0asm\1\0\0\0"
    engine = shutil.which("node")
    if engine:
        subprocess.run([engine, "-e", """
const fs=require('fs');
const mod=new WebAssembly.Module(fs.readFileSync(process.argv[1]));
const api=new WebAssembly.Instance(mod).exports;
if(api.answer()!==42)process.exit(1);
let funcs=WebAssembly.Module.exports(mod).filter(x=>x.kind==='function');
if(funcs.length!==1||funcs[0].name!=='answer')process.exit(2);
let empty=new WebAssembly.Module(fs.readFileSync(process.argv[2]));
if(WebAssembly.Module.exports(empty).some(x=>x.kind==='function'))process.exit(3);
""", str(web_path), str(empty)], check=True, timeout=30)

    paths = {Path(f["build_path"]) for rec in records.values() for f in rec["files"]}
    stats = {path: path.stat().st_mtime_ns for path in paths}
    products = (root / "products.json").read_bytes()
    hot = build_all()
    assert "Linking NVPTX" not in hot and "Linking WebAssembly" not in hot, hot
    assert {path: path.stat().st_mtime_ns for path in paths} == stats
    assert (root / "products.json").read_bytes() == products
    original_header = header.read_bytes()
    header.write_bytes(b"broken")
    build_all()
    assert header.read_bytes() == original_header
    receipt()
    primary.write_bytes(b"broken")
    build_all()
    assert ".target sm_75" in primary.read_text(encoding="utf-8")
    receipt()

    # An edit to a C member of an archive must invalidate both finals.
    before = web_path.read_bytes()
    (root / "adjust.c").write_text('int adjust(int x){return x+2;}', encoding="utf-8")
    build_all()
    assert web_path.read_bytes() != before
    if engine:
        subprocess.run([engine, "-e", """
const wasm=new WebAssembly.Instance(new WebAssembly.Module(require('fs').readFileSync(process.argv[1])));
if(wasm.exports.answer()!==43)process.exit(1);
""", str(web_path)], check=True, timeout=30)
    receipt()

    last_success = (root / "products.json").read_bytes()
    manifest.write_text(source.replace("_ZN3gpu6kernelEPi", "missing_kernel"), encoding="utf-8")
    failed = build("--target", "gpu", "--artifact-manifest", "products.json", ok=False)
    assert "missing_kernel" in failed, failed
    assert (root / "products.json").read_bytes() == last_success
    if ptxas:
        manifest.write_text(source.replace('ptxas_args = ["-v"]', 'ptxas_args = ["-o"]'), encoding="utf-8")
        failed = build("--target", "gpu", ok=False)
        assert "ptxas_args" in failed, failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--clang", required=True, type=Path)
    parser.add_argument("--ptxas", type=Path, help="Run optional offline real ptxas/CUBIN test")
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    invalid = str(Path(tempfile.gettempdir()) / "vyx-native-device-disabled-tool")
    env = dict(os.environ, VYX_PROJECT_ENGINE="native", VYX_CLANG=str(args.clang.resolve(strict=True)),
               VYX_CMAKE=invalid, VYX_NINJA=invalid, VYX_PYTHON=invalid,
               VYX_STDLIB=str(Path(__file__).resolve().parents[1] / "stdlib"))
    with tempfile.TemporaryDirectory(prefix="vyx-native-device-basic-") as tmp:
        verify_device(Path(tmp), compiler, env, hardware=False)
    with tempfile.TemporaryDirectory(prefix="vyx-native-device-advanced-") as tmp:
        advanced(Path(tmp), compiler, env, args.ptxas.resolve(strict=True) if args.ptxas else None)
    print("native device linking, incremental outputs, artifacts and offline verification passed")

