"""Exercise the standalone native compiler-version hook without CMake or shell.

Pass the actual build_compiler_version hook executable produced by the compiler
project, not vyxc.exe itself. The only writes are an isolated temporary Git
repository and its generated compiler-version.vyx.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def verify(root, hook, clang, mlir):
    repo = root / "version fixture"
    build = root / "build directory"
    (repo / "compiler" / "driver").mkdir(parents=True)
    (repo / "cmake").mkdir()
    build.mkdir()
    template = Path(__file__).resolve().parents[1] / "compiler" / "driver" / "version.vyx.in"
    target = repo / "compiler" / "driver" / "version.vyx.in"
    target.write_bytes(template.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    locator = repo / "cmake" / "CompilerVersion.cmake"
    locator.write_text("message(FATAL_ERROR \"native hook must never execute this\")\n")
    product = build / "compiler-version.vyx"
    env = dict(os.environ, VYX_BUILD_DIR=str(build), VYX_BUILD_CLANG=str(clang),
               VYX_BUILD_MLIR_OPT=str(mlir), VYX_CMAKE=str(root / "invalid-cmake"))
    tag_pattern = re.compile(r"^((?:transition/v|[vV])([0-9]+))-([0-9]+)-g([0-9a-f]+)$")

    def run(directory, arg, e=env):
        proc = subprocess.run([str(hook), arg], cwd=directory, env=e, capture_output=True, timeout=45)
        assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
        data = product.read_bytes()
        assert b"\r" not in data and b"@" + b"version@" not in data
        assert b"CMake: not invoked (native Vyx hook)" in data
        return data

    def expected_tool(tool):
        banner = subprocess.check_output([str(tool), "--version"], stderr=subprocess.DEVNULL)
        version = re.search(rb"version ([0-9]+\.[0-9]+(?:\.[0-9]+)?)", banner)
        return version.group(1) if version else b"unknown"

    def assert_info(data, version, base, commit):
        assert f"vyxc {version}\\n".encode() in data, data
        assert f"base-tag: {base}\\n".encode() in data, data
        assert f"commit-hash: {commit}\\n".encode() in data, data

    # No .git directory: no fabricated commit, tag, or version.
    baseline = run(repo, "cmake/CompilerVersion.cmake")
    assert_info(baseline, "0.0.0", "unknown", "unknown")
    assert b"Clang: " + expected_tool(clang) in baseline
    assert b"LLVM: " + expected_tool(mlir) in baseline
    assert b"MLIR: " + expected_tool(mlir) in baseline
    unchanged = product.stat().st_mtime_ns
    assert run(repo / "compiler", "../cmake/CompilerVersion.cmake") == baseline
    assert product.stat().st_mtime_ns == unchanged

    git = shutil.which("git")
    if not git:
        print("git unavailable: unknown provenance correctly verified")
        return

    def git_cmd(*args):
        return subprocess.check_output([git, "-C", str(repo), *args], stderr=subprocess.STDOUT).decode().strip()

    git_cmd("init")
    git_cmd("config", "user.name", "Vyx fixture")
    git_cmd("config", "user.email", "fixture@example.invalid")
    git_cmd("add", ".")
    git_cmd("commit", "-m", "fixture")
    commit = git_cmd("rev-parse", "HEAD")
    assert_info(run(repo, "cmake/CompilerVersion.cmake"), "0.0.0", "unknown", commit)
    git_cmd("tag", "transition/v7")
    git_cmd("commit", "--allow-empty", "-m", "increment")
    git_cmd("commit", "--allow-empty", "-m", "increment")
    git_cmd("tag", "v99.2")
    git_cmd("tag", "v99-rc")
    description = git_cmd("describe", "--tags", "--long", "--abbrev=64", "--always",
                          "--match", "transition/v[0-9]*", "--match", "V[0-9]*", "--match", "v[0-9]*",
                          "--exclude", "*[0-9][!0-9]*", "HEAD")
    match = tag_pattern.fullmatch(description)
    assert match and match.group(1) == "transition/v7" and match.group(3) == "2", description
    assert_info(run(repo / "compiler", "../cmake/CompilerVersion.cmake"),
                f"0.{match.group(2)}.{match.group(3)}", match.group(1), match.group(4))

    git_cmd("tag", "V12")
    git_cmd("commit", "--allow-empty", "-m", "next")
    commit = git_cmd("rev-parse", "HEAD")
    assert_info(run(repo, "cmake/CompilerVersion.cmake"), "0.12.1", "V12", commit)
    unknown_tools = dict(env, VYX_BUILD_CLANG=str(root / "missing-clang"),
                         VYX_BUILD_MLIR_OPT=str(root / "missing-mlir"))
    data = run(repo, "cmake/CompilerVersion.cmake", unknown_tools)
    assert b"Clang: unknown" in data and b"LLVM: unknown" in data and b"MLIR: unknown" in data
    assert_info(data, "0.12.1", "V12", commit)
    print("native hook provenance, tool banners, both project roots, LF, and stable output passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hook", required=True, type=Path)
    parser.add_argument("--clang", required=True, type=Path)
    parser.add_argument("--mlir", required=True, type=Path)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-native-version-") as tmp:
        verify(Path(tmp), options.hook.resolve(strict=True), options.clang.resolve(strict=True),
               options.mlir.resolve(strict=True))

