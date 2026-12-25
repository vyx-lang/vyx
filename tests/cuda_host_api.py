"""CUDA host ABI and native Vyx API regression. Never access a real GPU."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(command, *, cwd=None, env=None, code=0):
    proc = subprocess.run([str(x) for x in command], cwd=cwd, env=env,
                          text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=180)
    assert proc.returncode == code, proc.stdout
    return proc.stdout


def verify(options, root):
    env = dict(os.environ, VYX_CLANG=str(options.clang), VYX_CMAKE=str(options.cmake),
               VYX_NINJA=str(options.ninja), VYX_STDLIB=str(ROOT / "stdlib"))
    exe = ".exe" if os.name == "nt" else ""
    fake = root / ("fake" + exe)
    libraries = ["-ldl"] if os.name != "nt" else []
    run([options.clang, "-std=c11", "-Wall", "-Wextra", "-Werror", ROOT / "tests/cuda/host_api.c", *libraries,
         "-o", fake], env=env)
    assert "no GPU or driver was accessed" in run([fake], cwd=root, env=env)
    manifest = root / "Vyx.toml"
    config = '''[project]
name = "cuda_host_api"
default = "app"
[dependencies]
cuda = "std:cuda"
collections = "std:collections"
[targets.app]
sources = ["app.vyx"]
deps = ["cuda", "collections"]
'''
    manifest.write_text(config, encoding="utf-8")
    source = root / "app.vyx"
    shutil.copyfile(ROOT / "tests/cuda/host_api.vyx", source)
    receipt = root / "artifact.txt"
    build = [options.compiler, "build", "-j1", "--artifact-file", receipt]
    run(build, cwd=root, env=env)
    binary = Path(receipt.read_text().strip())
    # main exercises dimensions and rejects a negative ordinal before loading.
    # full_api is compiled and linked but deliberately never invoked.
    run([binary], cwd=root, env=env, code=42)

    # Negative ownership/representation cases fail at compile time, before
    # reaching a driver. Lifetime-bound contexts cannot be moved while a
    # child allocation lives; ordinary host pointers do not implement CudaPod.
    for case, diagnostic in (
        ("fn bad()->Result<usize,CudaError> { let d=Device::open(0)?; let b=d.allocate::<u32>(4)?; d.close()?; return Ok(b.len()); }", "owner is borrowed"),
        ("fn bad()->Result<(),CudaError> { let d=Device::open(0)?; let b=d.allocate::<rawptr>(4)?; return Ok(()); }", "type argument does not implement required trait"),
    ):
        source.write_text("module app; use std.cuda;\n" + case + "\nfn main()->i32 {return 42;}\n", encoding="utf-8")
        assert diagnostic in run(build, cwd=root, env=env, code=1)

    # An independent package copies the exact Vyx implementation and swaps
    # ONLY rt_cuda_open for a fake CUDA driver. Run the complete public API
    # flow, including destructors, transfers, capture and graph execution.
    # The real library remains a normal dependency in the preceding test.
    native = root / "native_fake"
    package = native / "fake_cuda"
    package.mkdir(parents=True)
    shutil.copyfile(ROOT / "stdlib/cuda/cuda.vyx", package / "cuda.vyx")
    pkg_manifest = (ROOT / "stdlib/cuda/Vyx.toml").read_text(encoding="utf-8")
    (package / "Vyx.toml").write_text(pkg_manifest.replace('"bridge.c"', '"native_fake.c"'), encoding="utf-8")
    (package / "native_fake.c").write_text('#define VYX_CUDA_FAKE_NATIVE\n#include "' + (ROOT / "tests/cuda/host_api.c").as_posix() + '"\n', encoding="utf-8")
    (native / "Vyx.toml").write_text(config.replace('cuda = "std:cuda"', 'cuda = { path = "fake_cuda" }'), encoding="utf-8")
    fixture = (ROOT / "tests/cuda/host_api.vyx").read_text(encoding="utf-8")
    (native / "app.vyx").write_text(fixture[:fixture.index("fn main()")]+'''
extern "C" { fn rt_cuda_fake_verified() -> i32; }
fn main()->i32 {
    let result = full_api(".version 8.7");
    return match result { case Ok(_) => rt_cuda_fake_verified(), case Err(e) => 100 + e.code };
}
''', encoding="utf-8")
    fake_receipt = native / "artifact.txt"
    run([options.compiler, "build", "-j1", "--artifact-file", fake_receipt], cwd=native, env=env)
    run([Path(fake_receipt.read_text().strip())], cwd=native, env=env, code=42)
    print("Validated std.cuda native host API, resource lifetimes and full fake-driver execution; no GPU code executed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("compiler", "clang", "cmake", "ninja"):
        parser.add_argument("--" + name, type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix="vyx cuda host ") as work:
        verify(parser.parse_args(), Path(work))
