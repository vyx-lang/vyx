"""Build the parallel TaskPool client without shipping sdk:parallel or oneTBB."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

TESTS = Path(__file__).resolve().parent


def prepare(root):
    root.mkdir()
    shutil.copyfile(TESTS / "stdlib_parallel_tasks.vyx", root / "app.vyx")
    (root / "Vyx.toml").write_text("""[project]
name = "portable_workers"
default = "app"
[dependencies]
scheduler = { sdk = "std:tasks", target = "portable" }
[targets.app]
sources = ["app.vyx"]
deps = ["scheduler"]
""", encoding="utf-8")


def build(compiler, root, env, triplet=None):
    receipt = root / "artifact.txt"
    args = ["--triplet", triplet] if triplet else []
    subprocess.run([compiler, "build", *args, "--artifact-file", receipt],
                   cwd=root, env=env, check=True)
    binary = Path(receipt.read_text(encoding="utf-8").strip())
    assert binary.is_file()
    assert not any("vyx_parallel" in p.name.lower() or "tbb" in p.name.lower()
                   for p in binary.parent.iterdir())
    # A development machine may already have oneTBB on PATH. Check loader
    # imports as well as deployment contents when LLVM's inspector is installed.
    tool = (shutil.which("llvm-readobj") or shutil.which("llvm-readobj-18"))
    clang = env.get("VYX_CLANG")
    if clang:
        sibling = Path(clang).with_name("llvm-readobj" + (".exe" if os.name == "nt" else ""))
        if sibling.is_file():
            tool = sibling
    if tool:
        imports = subprocess.check_output([tool, "--needed-libs", binary], text=True)
        needed = imports.partition("NeededLibraries [")[2].partition("]")[0].lower()
        assert needed.strip() and "tbb" not in needed and "vyx_parallel" not in needed, imports
    return binary


def verify(compiler, root, env):
    prepare(root)
    binary = build(compiler, root, env)
    for _ in range(4):
        result = subprocess.run([binary], cwd=root, env=env, timeout=30)
        assert result.returncode == 42, result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    args = parser.parse_args()
    env = dict(os.environ, VYX_STDLIB=str(TESTS.parent / "stdlib"))
    with tempfile.TemporaryDirectory(prefix="vyx-portable-workers-") as scratch:
        verify(args.compiler.resolve(strict=True), Path(scratch) / "client", env)
