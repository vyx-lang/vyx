"""Build a real consumer, check the C++ link, then run without the SDK or DCI."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def verify(compiler, nm, root):
    repo = Path(__file__).resolve().parents[1]
    sdk = root / "relocated SDK"
    for name in ("logger", "io", "collections", "tasks", "wasm_runtime", "prelude"):
        shutil.copytree(repo / "stdlib" / name, sdk / name)
    tool = repo / "tools" / "dci" / "dci.py"
    env = dict(os.environ, VYX_STDLIB=str(sdk), VYX_DCI_TOOL=str(tool), VYX_PYTHON=sys.executable)
    if env.get("VYX_SPDLOG_ARCHIVE"):
        env["VYX_SPDLOG_ARCHIVE"] = str(Path(env["VYX_SPDLOG_ARCHIVE"]).resolve(strict=True))
    project = root / "log client"
    project.mkdir()
    shutil.copyfile(repo / "tests" / "stdlib_logger.vyx", project / "main.vyx")
    (project / "Vyx.toml").write_text('''[project]
name = "test_logging"
default = "app"
[dependencies]
logs = "std:logger"
[targets.app]
sources = ["main.vyx"]
deps = ["logs"]
''', encoding="utf-8")

    def build(*args, failure=None, **overrides):
        run = subprocess.run([compiler, "build", "-j4", "--artifact-file", "app.txt", *args],
                             cwd=project, env=env | overrides, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=300)
        if failure is not None:
            assert run.returncode and failure in run.stdout, run.stdout.decode(errors="replace")
        elif run.returncode:
            raise AssertionError(run.stdout.decode(errors="replace"))

    pinned = sdk / "logger" / "native" / "bindings.vyx"
    deps = subprocess.check_output([compiler, pinned, "--emit=deps"], cwd=project, env=env)
    assert b"module std.logger.native" in deps and b"dci spdlog.dcib" in deps, deps
    original = pinned.read_bytes()
    build()
    binary = Path((project / "app.txt").read_text(encoding="utf-8").strip())
    work = binary.parent.parent
    generated = work / "std.logger"
    binding = generated / "spdlog.vyx"
    contract = generated / "spdlog.dcib"
    lib = generated / ("spdlog.lib" if os.name == "nt" else "libspdlog.a")
    instances = generated / "build" / "instances.cpp"
    instance_lib = generated / ("spdlog_instances.lib" if os.name == "nt" else "libspdlog_instances.a")
    files = [contract, binding, lib, instances, instance_lib]
    assert all(p.is_file() for p in files)
    assert not list(sdk.rglob("*.dcib")) and not list(sdk.rglob("*.tar.gz"))
    assert binding.read_bytes() == original
    report = root / "measured.json"
    subprocess.run([sys.executable, tool, "decode", contract, report], check=True)
    api = json.loads(report.read_text(encoding="utf-8"))["exports"]
    assert not api["rejected_symbols"]
    symbols = {item["name"]: item for item in api["symbols"]}
    required = {"log", "get_level", "set_level", "flush_on", "should_log"}
    assert required | {"dump_backtrace", "disable_backtrace"} <= symbols.keys()
    view = symbols["log"]["params"][1]
    assert view["ownership"] == "borrow" and view["type"]["reference"] == "reference"
    assert view["type"]["pointee_const"] and "basic_string_view" in view["type"]["name"]
    materialized = instances.read_text(encoding="utf-8")
    assert "template void log(" in materialized
    assert not any(token in materialized for token in ('extern "C"', 'measure_', '__asm__', 'return '))
    assert not list((sdk / "logger").rglob("*.cpp"))
    archive, = binary.parent.glob("*std.logger*logger.*")
    refs = subprocess.check_output([nm, "-u", archive])
    for name in required:
        link = symbols[name]["link_name"].encode()
        assert b"spdlog" in link and link in refs, refs
    assert b"measure_" not in refs
    assert symbols["log"]["link_name"].encode() not in original
    assert b"message: &str" in original and b":pn;" in original

    stamp = [p.stat().st_mtime_ns for p in files]
    build("--locked")
    assert stamp == [p.stat().st_mtime_ns for p in files], "warm build recreated native dependencies"
    # The staged declaration can be restored or updated without remeasuring spdlog.
    binding.unlink()
    build("--locked")
    assert binding.read_bytes() == original
    pinned.write_bytes(original.replace(b":pn;", b":np;"))
    build("--locked", failure=b"storage or lifecycle plan differs")
    pinned.write_bytes(original.replace(b"get_level() -> i32", b"get_level() -> i64"))
    build("--locked", failure=b"DCI signature missing or unsupported in contract")
    pinned.write_bytes(original)
    build("--locked")
    assert binding.read_bytes() == original
    assert all(p.stat().st_mtime_ns == t for p, t in zip(files, stamp) if p != binding)
    bad = root / "incorrect archive.tar.gz"
    bad.write_bytes(b"invalid spdlog source")
    build("--locked", failure=b"SHA-256 mismatch", VYX_SPDLOG_ARCHIVE=str(bad))

    moved = root / binary.name
    shutil.copy2(binary, moved)
    contract.unlink()
    binding.unlink()
    result = subprocess.run([moved], cwd=root, env=dict(env, VYX_PYTHON="absent", VYX_DCI_TOOL="absent",
                                                      VYX_STDLIB="absent"),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
    assert result.returncode == 42, result
    lines = result.stdout.splitlines()
    expected = [b"[warning] warning-message", b"[trace] trace-message", b"[debug] debug-message",
                "[info] 中文 {} %s\0ok".encode(), b"[error] error-message", b"[critical] critical-message"]
    assert len(lines) == len(expected) and all(line.endswith(msg) for line, msg in zip(lines, expected)), lines


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--nm", type=Path, required=True)
    args = parser.parse_args()
    if not os.environ.get("VYX_SPDLOG_ARCHIVE") and os.environ.get("VYX_LOGGER_TESTS") != "1":
        print("Set VYX_SPDLOG_ARCHIVE for an offline build or VYX_LOGGER_TESTS=1 to fetch the pinned source")
        sys.exit(77)
    with tempfile.TemporaryDirectory(prefix="vyx-log-") as folder:
        verify(args.compiler.resolve(), args.nm, Path(folder))
