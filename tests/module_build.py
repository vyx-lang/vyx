"""Exercise the module graph with real compiler, Ninja, and linker processes."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def command(*args, succeeds=True):
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if (result.returncode == 0) != succeeds:
        raise RuntimeError(f"{args} returned {result.returncode}\n{result.stdout}")
    return result.stdout


def check_graph(args, root):
    src = root / "project"
    src.mkdir()
    build = root / "build"
    files = {
        "numbers": "module base.num; pub fn num() -> i32 { return hidden(); }",
        "private": "module base.num; fn hidden() -> i32 { return 17; }",
        "left": "module client.left; use base.num as numbers; pub fn left() -> i32 { return numbers::num(); }",
        "right": "module client.right; use base; pub fn right() -> i32 { return num.num(); }",
        "offset": '@[version("1.0.0")] module independent; @[migrate("0.9.0","1.0.0",fromSig=fn adjust()->i32;)] @[variant("fast")] pub fn delta() -> i32 { return 8; }',
        "app": 'module app; use client.left; use client.right; use delta = independent.delta@1.0.0["fast"]; '
               'use migrated = independent.adjust@0.9.0["fast"]; '
               "fn main() -> i32 { return left() + right() + delta() + migrated() - 8; }",
    }
    for name, source in files.items():
        (src / f"{name}.vyx").write_text(source, encoding="utf-8")
    (src / "CMakeLists.txt").write_text(
        'cmake_minimum_required(VERSION 3.20)\nproject(ModuleClient LANGUAGES NONE)\n'
        'include("${HELPER}")\n'
        'vyx_add_executable(program COMPILER "${COMPILER}" CLANG "${CLANG}" RUNTIME "${RUNTIME}"\n'
        '    SOURCES app.vyx right.vyx numbers.vyx left.vyx private.vyx offset.vyx)\n'
        'get_target_property(executable program VYX_EXECUTABLE)\n'
        'file(WRITE "${CMAKE_BINARY_DIR}/location" "${executable}")\n', encoding="utf-8")
    command(args.cmake, "-S", src, "-B", build, "-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={args.ninja}",
            f"-DHELPER={args.helper}", f"-DCOMPILER={args.compiler}", f"-DCLANG={args.clang}",
            f"-DRUNTIME={args.runtime}")
    make = [args.cmake, "--build", build, "--parallel", "4"]
    command(*make)
    executable = Path((build / "location").read_text(encoding="utf-8"))
    def result(expected):
        actual = subprocess.run([executable]).returncode
        if actual != expected:
            raise AssertionError(f"program returned {actual}, expected {expected}")

    result(42)
    artifact_dir = executable.parent
    def timestamps():
        return {p.relative_to(artifact_dir).as_posix(): p.stat().st_mtime_ns
                for p in artifact_dir.rglob("*") if p.is_file()}

    def check_rebuild(edited, changed):
        before = timestamps()
        for name, text in edited.items():
            (src / f"{name}.vyx").write_text(text, encoding="utf-8")
        log = command(*make)
        after = timestamps()
        actual = {name for name in before if before[name] != after[name]}
        if actual != changed:
            raise AssertionError(f"expected {changed}, changed {actual}\n{log}")

    check_rebuild({}, set())
    check_rebuild({"private": files["private"].replace("17", "18")},
                  {"objects/base.num.o", executable.name})
    result(44)
    check_rebuild({"numbers": files["numbers"] + "\npub fn added() -> i32 { return 1; }"},
                  {"interfaces/base/num.vyi", "objects/base.num.o", "objects/client.left.o",
                   "objects/client.right.o", "objects/app.o", executable.name})
    check_rebuild({}, set())
    # Changing an import must regenerate the graph without manual reconfiguration.
    (src / "left.vyx").write_text(files["left"].replace("base.num", "missing.unit"), encoding="utf-8")
    if "imports missing module missing.unit" not in command(*make, succeeds=False):
        raise AssertionError("missing import was not diagnosed")

    # Close a cycle. Each member must publish an independent interface and
    # object, including when neither artifact existed at the start.
    (src / "left.vyx").write_text(files["left"] +
        "\npub fn even(n: i32) -> bool { if (n == 0) { return true; } return numbers::odd(n - 1); }",
        encoding="utf-8")
    (src / "numbers.vyx").write_text(
        "module base.num; use client.left; "
        "pub fn num() -> i32 { if (even(4)) { return hidden(); } return 0; } "
        "pub fn odd(n: i32) -> bool { if (n == 0) { return false; } return even(n - 1); }",
        encoding="utf-8")
    command(args.cmake, "--build", build, "--target", "clean")
    command(*make)
    result(44)
    check_rebuild({}, set())
    check_rebuild({"private": files["private"].replace("17", "19")},
                  {"objects/base.num.o", executable.name})
    result(46)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for option in ("cmake", "ninja", "helper", "compiler", "clang", "runtime"):
        parser.add_argument(f"--{option}", required=True)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx module build ") as folder:
        check_graph(options, Path(folder))
