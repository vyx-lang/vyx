"""Compare default u32 -> u32 dictionaries with pre-generated identical input."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE.parent))
from compare import checked, command_for, pin_runtime

PHASES = ("insert", "hit", "miss", "update", "remove")


def cpu_name():
    if os.name == "nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    return platform.processor() or platform.machine()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vyxc", required=True, type=Path)
    parser.add_argument("--runtime", type=Path, help="defaults to vyx_runtime.a beside vyxc")
    parser.add_argument("--cc", default="clang")
    parser.add_argument("--cxx", default="clang++")
    parser.add_argument("--rustc", default="rustc")
    parser.add_argument("--sizes", nargs="+", type=int, default=[16384, 524288, 524289])
    parser.add_argument("--rounds", type=int, default=11)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--cpu", type=int, default=2)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.rounds < 2 or args.warmups < 0 or any(not 1 <= n <= 2**26 for n in args.sizes):
        parser.error("need at least two rounds, nonnegative warmups and sizes between 1 and 2^26")
    vyxc = args.vyxc.resolve(strict=True)
    runtime = (args.runtime or vyxc.with_name("vyx_runtime.a")).resolve(strict=True)
    tools = {}
    for name in ("cc", "cxx", "rustc"):
        tools[name] = shutil.which(getattr(args, name))
        if not tools[name]:
            parser.error(f"could not locate {getattr(args, name)}")
    report = {
        "platform": platform.platform(), "processor": cpu_name(), "logical_cpu": args.cpu,
        "opt_level": 2, "sizes": args.sizes, "warmups": args.warmups, "rounds": args.rounds,
        "schedule_seed": 20261210, "phases": PHASES,
        "fixture": "unique mixed u32 keys, shuffled hits, disjoint misses, reverse-hit deletion",
        "vyxc_sha256": hashlib.sha256(vyxc.read_bytes()).hexdigest(),
        "stdlib_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "clang": checked([tools["cxx"], "--version"])[1].decode().strip(),
        "rust": checked([tools["rustc"], "-vV"])[1].decode().strip(),
        "commands": [], "samples": [], "summary_ns_per_op": {},
    }
    rng = random.Random(report["schedule_seed"])
    seeds = [rng.getrandbits(32) for _ in range(args.warmups + args.rounds)]
    modules = sorted((ROOT / "stdlib" / "collections").glob("*.vyx"))
    with tempfile.TemporaryDirectory(prefix="vyx-dict-") as temp:
        build = Path(temp)
        fixture = build / "fixture.o"
        obj = build / "dict.o"
        bins = {name: build / (name + (".exe" if os.name == "nt" else ""))
                for name in ("Vyx", "Rust", "Cpp")}
        cpp = command_for("C++", tools["cxx"], HERE / "dict.cpp", bins["Cpp"], 2)
        rust = command_for("Rust", tools["rustc"], HERE / "dict.rs", bins["Rust"], 2)
        module_args = [arg for path in modules for arg in ("--module-source", path)]
        for cmd in ([tools["cc"], "-O2", "-c", HERE / "fixture.c", "-o", fixture],
                    [vyxc, HERE / "dict.vyx", *module_args, "-O2", "--emit=obj", "-o", obj],
                    [tools["cc"], obj, fixture, runtime, "-o", bins["Vyx"]],
                    [*cpp, fixture], [*rust, "-C", f"link-arg={fixture}"]):
            checked(cmd)
            report["commands"].append([str(x).replace(temp, "<build>").replace(str(ROOT), "<repo>") for x in cmd])

        with pin_runtime(args.cpu):
            for n in args.sizes:
                for round_id in range(-args.warmups, args.rounds):
                    seed = seeds[round_id + args.warmups]
                    names = list(bins)
                    rng.shuffle(names)
                    for name in names:
                        _, stdout = checked([bins[name]], f"{n} {seed}\n".encode())
                        times = [float(word) for word in stdout.split()]
                        if len(times) != len(PHASES) or min(times) <= 0:
                            raise ValueError(f"bad timing output: {stdout!r}")
                        if round_id >= 0:
                            report["samples"].append(dict(size=n, round=round_id, seed=seed,
                                                          language=name, ms=times))
                summary = report["summary_ns_per_op"][str(n)] = {}
                for name in bins:
                    rows = [row["ms"] for row in report["samples"]
                            if row["language"] == name and row["size"] == n]
                    summary[name] = {}
                    for phase, samples in zip(PHASES, zip(*rows)):
                        ns = [ms * 1e6 / n for ms in samples]
                        lo, _, hi = statistics.quantiles(ns, n=4, method="inclusive")
                        summary[name][phase] = dict(median=round(statistics.median(ns), 2),
                                                    p25=round(lo, 2), p75=round(hi, 2))
                    print(n, name, {p: summary[name][p]["median"] for p in PHASES}, flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
