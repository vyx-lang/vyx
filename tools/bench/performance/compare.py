"""Measure clean single-unit native builds and checked executable runs."""
import argparse
import contextlib
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import subprocess
import tempfile
import time

from generate_compile_case import generate


HERE = Path(__file__).resolve().parent
EXTENSIONS = {"Vyx": "vyx", "C++": "cpp", "Rust": "rs"}
KERNEL_OUTPUTS = {"scalar": b"1FEED251\n", "memory": b"00035F47\n"}


@contextlib.contextmanager
def pin_runtime(cpu):
    """Child processes inherit the timing driver's affinity at launch."""
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        mask = ctypes.c_size_t()
        system = ctypes.c_size_t()
        process = ctypes.c_void_p(-1)
        if not kernel.GetProcessAffinityMask(process, ctypes.byref(mask), ctypes.byref(system)):
            raise ctypes.WinError(ctypes.get_last_error())
        def set_mask(bits):
            if not kernel.SetProcessAffinityMask(process, ctypes.c_size_t(bits)):
                raise ctypes.WinError(ctypes.get_last_error())
        set_mask(1 << cpu)
        try:
            yield
        finally:
            set_mask(mask.value)
    else:
        old = os.sched_getaffinity(0)
        os.sched_setaffinity(0, {cpu})
        try:
            yield
        finally:
            os.sched_setaffinity(0, old)


def checked(command, data=None):
    start = time.perf_counter_ns()
    proc = subprocess.run(command, input=data, capture_output=True, timeout=180)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    if proc.returncode:
        raise RuntimeError(f"{command}: {proc.returncode}\n{proc.stderr.decode(errors='replace')}")
    return elapsed, proc.stdout.replace(b"\r\n", b"\n")


def command_for(lang, tool, source, exe, level):
    if lang == "Vyx":
        return [tool, source, f"-O{level}", "--emit=exe", "-o", exe]
    if lang == "C++":
        return [tool, "-std=c++20", f"-O{level}", source, "-o", exe]
    return [tool, "--edition=2021", "-C", f"opt-level={level}", "-C", "debuginfo=0",
            "-C", "lto=off", "-C", "overflow-checks=off", source, "-o", exe]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vyxc", required=True)
    parser.add_argument("--cxx", default="clang++")
    parser.add_argument("--rustc", default="rustc")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cpu", type=int, default=0)
    parser.add_argument("--functions", type=int, default=256)
    parser.add_argument("--build-runs", type=int, default=7)
    parser.add_argument("--run-runs", type=int, default=9)
    args = parser.parse_args()
    if min(args.functions, args.build_runs, args.run_runs) < 1:
        parser.error("counts must be positive")
    tools = {}
    for lang, path in zip(EXTENSIONS, (args.vyxc, args.cxx, args.rustc)):
        resolved = shutil.which(path)
        if not resolved:
            parser.error(f"missing {lang} compiler: {path}")
        # Clang and rustup select their driver from the invocation name.
        tools[lang] = os.path.abspath(resolved)

    rng = random.Random(7103)
    report = dict(platform=platform.platform(), cpu=platform.processor(), arguments=vars(args).copy(),
                  compilers=tools, commands={}, sources={}, samples_ms={}, checksums={})
    report["versions"] = {lang: checked([tools[lang], flag])[1].decode().strip()
                          for lang, flag in (("C++", "--version"), ("Rust", "-vV"))}
    report["vyxc_sha256"] = hashlib.sha256(Path(tools["Vyx"]).read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix="vyx-perf-") as temp:
        folder = Path(temp)
        scale_output = generate(folder, args.functions)
        expected = {"scale": scale_output, **KERNEL_OUTPUTS}
        report["checksums"] = {key: value.decode().strip() for key, value in expected.items()}
        builds = {}
        for name in ("kernels", "scale"):
            for lang, ext in EXTENSIONS.items():
                source = (HERE if name == "kernels" else folder) / f"{name}.{ext}"
                report["sources"][source.name] = hashlib.sha256(source.read_bytes()).hexdigest()
                for level in range(4):
                    exe = folder / f"{name}-{ext}-{level}.exe"
                    cmd = command_for(lang, tools[lang], source, exe, level)
                    key = f"{name}/{lang}/O{level}"
                    builds[key] = (cmd, exe)
                    report["commands"][key] = [str(x).replace(str(folder), "<temp>") for x in cmd]
        def measure(keys, count, action):
            for round_id in range(count + 1):
                rng.shuffle(keys)
                for key in keys:
                    elapsed = action(key)
                    if round_id:
                        report["samples_ms"].setdefault(key, []).append(elapsed)
        def build(key):
            cmd, exe = builds[key]
            exe.unlink(missing_ok=True)
            elapsed, _ = checked(cmd)
            if key.startswith("scale/") and checked([exe], b"G")[1] != expected["scale"]:
                raise RuntimeError(f"wrong result: {key}")
            return elapsed
        measure(list(builds), args.build_runs, build)
        print("Clean builds measured.", flush=True)
        def run(key):
            workload, lang, level = key.split("/")
            exe = builds[f"kernels/{lang}/{level}"][1]
            elapsed, output = checked([exe], b"AG" if workload == "scalar" else b"BG")
            if output != expected[workload]:
                raise RuntimeError(f"{key}: got {output!r}, expected {expected[workload]!r}")
            return elapsed
        with pin_runtime(args.cpu):
            measure([f"{work}/{lang}/O{level}" for work in KERNEL_OUTPUTS
                     for lang in tools for level in range(4)], args.run_runs, run)
    report["medians_ms"] = {k: round(statistics.median(v), 3) for k, v in sorted(report["samples_ms"].items())}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf8")
    print(json.dumps(report["medians_ms"], indent=2))


if __name__ == "__main__":
    main()
