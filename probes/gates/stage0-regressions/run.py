"""Check the recorded SDK bootstrap defects with a rebuilt Windows SDK."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time


HERE = Path(__file__).resolve().parent
PRODUCER = HERE / "producer.vyx"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--cc", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    compiler, runtime, cc = (path.resolve(strict=True) for path in
                             (args.compiler, args.runtime, args.cc))
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, VYX_RUNTIME_ROOT=str(runtime.parent))
    env["PATH"] = os.pathsep.join(map(str, (compiler.parent, runtime.parent,
                                          cc.parent, env["PATH"])))
    records = []

    def check(name, argv, *, cwd=output, expected=0, validate=None):
        command = list(map(str, argv))
        start = time.monotonic()
        log = output / (name + ".log")
        try:
            with log.open("wb") as stream:
                process = subprocess.run(command, cwd=cwd, env=env, stdout=stream,
                                         stderr=subprocess.STDOUT, timeout=120)
            status = process.returncode
        except subprocess.TimeoutExpired:
            status = None
        passed = status == expected and (validate is None or validate())
        records.append({"name": name, "command": command, "exit": status,
                        "expected": expected, "passed": passed,
                        "seconds": round(time.monotonic() - start, 3),
                        "log": str(log)})
        print(name, "PASS" if passed else "FAIL", flush=True)
        return passed

    producer_dir = output / "producer"
    producer_dir.mkdir()
    source = producer_dir / "model.vyx"
    shutil.copyfile(PRODUCER, source)
    interface_root = output / "interfaces"
    module_dir = interface_root / "stage0_probe"
    module_dir.mkdir(parents=True)
    interface = module_dir / "model.vyi"

    def valid_interface(path):
        text = path.read_text(encoding="utf-8")
        fields = re.search(r"public struct stage0_probe\.model\.Coordinate[^\n]*\{([^}]*)\}", text)
        return (fields is not None and "root: u64;" in fields[1]
                and "fn " not in fields[1]
                and text.count("fn compare(") == text.count("fn read(") == 1)

    full = check("interface-full", [compiler, "--src=file", source, "--emit=vyi",
                                    "-o", interface], cwd=producer_dir,
                 validate=lambda: interface.is_file() and valid_interface(interface))
    shallow = output / "shallow.vyi"
    check("interface-shallow", [compiler, "--src=file", source, "--emit=vyi",
                                "--vyi-shallow", "-o", shallow], cwd=producer_dir,
          validate=lambda: shallow.is_file() and valid_interface(shallow))
    consumer_source = """use stage0_probe.model;
fn root_of(value: Coordinate) -> u64 { return value.root; }
fn main() -> i32 {
    let second = coordinate(2u64);
    let coordinate = coordinate(40u64);
    if ((&coordinate).compare(&second) <= 0) { return 1; }
    if ((&coordinate).read() != 40u64) { return 2; }
    return (root_of(coordinate) + root_of(second)) as i32;
}
"""
    type_model_dir = output / "type-model"
    type_model_dir.mkdir()
    type_model = type_model_dir / "model.vyx"
    type_model.write_text("""module stage0_probe.types;
public struct ContentKey { public a: u64; }
public fn graph() -> u64 { return 42u64; }
""", encoding="utf-8")
    source_imports = {
        "imported-type": """use stage0_probe.types;
fn word(k: ContentKey) -> u64 { return k.a; }
fn main() -> i32 { return word(ContentKey { a: 42u64 }) as i32; }
""",
        "imported-factory": """use stage0_probe.types;
fn main() -> i32 { var graph=graph(); return graph as i32; }
""",
    }
    for name, text in source_imports.items():
        imported = output / name
        imported.mkdir()
        entry = imported / "main.vyx"
        entry.write_text(text, encoding="utf-8")
        module_sources = imported / "modules.txt"
        with module_sources.open("w", encoding="utf-8") as output_stream:
            print(type_model, file=output_stream)
        executable = imported / "main.exe"
        if check(f"{name}-compile", [
                compiler, "--src=file", entry, "--module-sources-file", module_sources,
                "--emit=exe", "-O0", "-o", executable], cwd=imported):
            check(f"{name}-run", [executable], cwd=imported, expected=42)

    if full:
        producer_obj = output / "producer.obj"
        if check("interface-producer-object", [compiler, "--src=file", source,
                "--emit=obj", "--export-all", "-O0", "-o", producer_obj], cwd=producer_dir):
            consumer = output / "consumer"
            consumer.mkdir()
            entry = consumer / "main.vyx"
            entry.write_text(consumer_source, encoding="utf-8")
            executable = consumer / "main.exe"
            if check("interface-consumer-compile", [
                    compiler, "--src=file", entry, "--interface-root", interface_root,
                    "--link-obj", producer_obj, "--emit=exe", "-O0", "-o", executable],
                    cwd=consumer):
                check("interface-consumer-run", [executable], cwd=consumer, expected=42)

    borrow = output / "borrow"
    borrow.mkdir()
    entry = borrow / "main.vyx"
    shutil.copyfile(HERE / "borrow_growth.vyx", entry)
    metrics = borrow / "metrics.obj"
    if check("memory-metrics", [cc, "-O2", "-c", HERE / "metrics.c", "-o", metrics]):
        for opt in (0, 2):
            executable = borrow / f"borrow-O{opt}.exe"
            if check(f"borrow-O{opt}-compile", [
                    compiler, "--src=file", entry, "--no-implicit-std", "--emit=exe",
                    f"-O{opt}", "--link-obj", metrics, "-o", executable], cwd=borrow):
                check(f"borrow-O{opt}-run", [executable], cwd=borrow)
        registry = borrow / "registry.exe"
        if check("registry-compile", [cc, "-O2", HERE / "registry.c", metrics,
                                      runtime, "-o", registry]):
            check("registry-run", [registry], cwd=borrow)
            check("registry-churn-run", [registry, "churn"], cwd=borrow)
            check("registry-dense-run", [registry, "dense"], cwd=borrow)

    stack = output / "stack"
    stack.mkdir()
    for size in (65536, 262144):
        case = stack / str(size)
        case.mkdir()
        entry = case / "main.vyx"
        entry.write_text(f"""fn main() -> i32 {{
    var buffer: [u8; {size}];
    if (buffer[{size // 2}] != 0u8) {{ return 1; }}
    buffer[0] = 17u8;
    buffer[{size - 1}] = 25u8;
    return (buffer[0] + buffer[{size - 1}]) as i32;
}}
""", encoding="utf-8")
        for opt in (0, 2):
            name = f"stack-{size}-O{opt}"
            executable = case / f"{name}.exe"
            if check(name + "-compile", [
                    compiler, "--src=file", entry, "--no-implicit-std", "--emit=exe",
                    f"-O{opt}", "-o", executable], cwd=case):
                check(name + "-run", [executable], cwd=case, expected=42)

    passed = all(record["passed"] for record in records)
    report = {"passed": passed, "records": records, "inputs": {}}
    backend = compiler.parent / "vyx_compiler_backend.dll"
    inputs = [compiler, runtime, cc, PRODUCER, HERE / "borrow_growth.vyx",
              HERE / "metrics.c", HERE / "registry.c", Path(__file__).resolve()]
    if backend.is_file():
        inputs.append(backend)
    for artifact in inputs:
        with artifact.open("rb") as stream:
            report["inputs"][str(artifact)] = hashlib.file_digest(stream, "sha256").hexdigest()
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
