"""Time project builds, count scheduled modules, and verify every executable."""
import argparse
from pathlib import Path
import statistics
import subprocess
import tempfile
import time


def measure(root, compiler, modules, jobs, repeats):
    (root / "Vyx.toml").write_text('[project]\nname="bench"\n[targets.app]\nsources=["*.vyx"]\n')
    for i in range(modules):
        (root / f"m{i}.vyx").write_text(f"module m{i}; pub fn value{i}()->i32 {{ return {i}; }}")
    imports = " ".join(f"use m{i};" for i in range(modules))
    (root / "main.vyx").write_text("module app; " + imports + " fn main()->i32 { return value0(); }")

    def build(phase, expected):
        start = time.perf_counter()
        process = subprocess.run([compiler, "build", f"-j{jobs}", "--artifact-file", "exe.txt"],
                                 cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        elapsed = time.perf_counter() - start
        log = process.stdout
        if process.returncode:
            raise RuntimeError(log)
        program = (root / "exe.txt").read_text().strip()
        result = subprocess.run([program], cwd=root, timeout=10)
        if result.returncode != expected:
            raise RuntimeError(f"{phase} returned {result.returncode}, expected {expected}\n{log}")
        print(f"{phase:16s} {elapsed:.3f}s   modules={log.count('Compiling Vyx module')}   "
              f"interfaces={log.count('Publishing Vyx interface')}", flush=True)
        return elapsed

    build("cold", 0)
    samples = [build("unchanged", 0) for _ in range(repeats)]
    print(f"unchanged median {statistics.median(samples):.3f}s")
    (root / "m0.vyx").write_text("module m0; pub fn value0()->i32 { return 42; }")
    build("body edit", 42)
    build("after edit", 42)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--modules", type=int, default=12, help="library modules imported by the entry module")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--repeats", type=int, default=3)
    options = parser.parse_args()
    if min(options.modules, options.jobs, options.repeats) < 1:
        parser.error("module, job and repeat counts must be positive")
    with tempfile.TemporaryDirectory(prefix="vyx-inc-") as folder:
        measure(Path(folder), options.compiler.resolve(), options.modules, options.jobs, options.repeats)
