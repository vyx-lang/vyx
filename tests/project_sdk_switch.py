"""An SDK relocation must not reuse an incompatible CMake source cache."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(args, root):
    repo = Path(__file__).resolve().parents[1]
    project = root / "project"
    project.mkdir()
    manifest = project / "Vyx.toml"
    manifest.write_text(
        '[project]\nname="sdk_switch"\ndefault="app"\n'
        '[targets.app]\nkind="exe"\nsources=["main.vyx"]\n',
        encoding="utf-8",
    )
    (project / "main.vyx").write_text(
        "module sdk_switch; fn main()->i32 {return 23;}\n",
        encoding="utf-8",
    )
    script_paths = []
    # Only the SDK project-script path varies; even byte-identical graph
    # files in different SDK locations must have independent CMake caches.
    for label in ("SDK A", "SDK B"):
        sdk = root / label
        shutil.copytree(repo / "cmake", sdk / "cmake")
        script_paths.append(sdk / "cmake" / "project" / "build.cmake")

    common = dict(os.environ, VYX_CLANG=args.clang, VYX_CMAKE=args.cmake,
                  VYX_NINJA=args.ninja)
    common.setdefault("VYX_STDLIB", str(repo / "stdlib"))

    def invoke(index, *flags, code=0):
        env = dict(common, VYX_PROJECT=str(script_paths[index]))
        command = [args.compiler, *flags, "--manifest", str(manifest), "-j2"]
        result = subprocess.run(command, cwd=project, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=120)
        assert result.returncode == code, (command, index, result.returncode, result.stdout)
        return result.stdout

    def artifact(index, label):
        receipt = project / (label + ".txt")
        log = invoke(index, "build", "--target", "app", "--artifact-file", str(receipt))
        executable = Path(receipt.read_text(encoding="utf-8").strip())
        assert executable.is_file(), executable
        assert subprocess.run([str(executable)], cwd=project, timeout=20).returncode == 23
        cache = executable.parents[1] / "CMakeCache.txt"
        source_line = next(line for line in cache.read_text(encoding="utf-8").splitlines()
                           if line.startswith("CMAKE_HOME_DIRECTORY:INTERNAL="))
        assert Path(source_line.split("=", 1)[1]).resolve() == (
            script_paths[index].parent / "graph"
        ).resolve(), source_line
        return executable, cache, log

    first, first_cache, _ = artifact(0, "a")
    first_time = first.stat().st_mtime_ns
    first_hash = digest(first_cache)
    second, second_cache, _ = artifact(1, "b")
    second_time = second.stat().st_mtime_ns
    assert first != second and first_cache != second_cache
    assert digest(first_cache) == first_hash and first.stat().st_mtime_ns == first_time
    second_hash = digest(second_cache)
    second_again, _, log = artifact(1, "b-again")
    assert second_again == second and "no work to do" in log, log
    assert second.stat().st_mtime_ns == second_time
    first_again, _, log = artifact(0, "a-again")
    assert first_again == first and "no work to do" in log, log
    assert first.stat().st_mtime_ns == first_time and digest(second_cache) == second_hash
    invoke(0, "run", "--target", "app", code=23)
    invoke(1, "run", "--target", "app", code=23)
    invoke(0, "check", "--target", "app")
    invoke(1, "check", "--target", "app")
    print("SDK graph A/B caches isolated; no cache deletion, repeated builds incremental")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--clang", required=True)
    parser.add_argument("--cmake", required=True)
    parser.add_argument("--ninja", required=True)
    arguments = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-sdk-switch-") as folder:
        verify(arguments, Path(folder).resolve())
