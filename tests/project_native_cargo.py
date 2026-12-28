"""Isolated native Cargo/DCI project: offline, no CMake/Ninja, content validation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def verify(root: Path, compiler: Path) -> None:
    env = dict(os.environ, VYX_PROJECT_ENGINE="native",
               VYX_CMAKE=str(root / "forbidden-cmake"),
               VYX_NINJA=str(root / "forbidden-ninja"),
               PYTHONDONTWRITEBYTECODE="1", CARGO_NET_OFFLINE="true")
    cargo = root / "actual rust dependency"
    source = cargo / "src"
    source.mkdir(parents=True)
    (cargo / "Cargo.toml").write_text('''[package]
name = "native_cargo_fixture"
version = "0.1.0"
edition = "2021"
[features]
default = ["bonus"]
bonus = []
''', encoding="utf-8")
    (source / "lib.rs").write_text('''mod nested;
pub fn add(a:i32,b:i32)->i32 { nested::sum(a,b) + cfg!(feature="bonus") as i32 }
pub fn excluded()->i32 { 99 }
''', encoding="utf-8")
    nested = source / "nested.rs"
    nested.write_text("pub fn sum(a:i32,b:i32)->i32 { a+b }\n", encoding="utf-8")
    # Single crate, no network/crates.io. Explicitly lock before Vyx starts.
    subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=cargo,
                   env=env, check=True, timeout=60)
    (root / "main.vyx").write_text("module client; use ffi.rustmath; fn main()->i32{return add(20,22);}\n", encoding="utf-8")
    manifest = root / "Vyx.toml"
    config = '''[project]
name = "cargo-native-fixture"
default = "app"
[dependencies.rustmath]
cargo = "actual rust dependency"
module = "ffi.rustmath"
items = ["add"]
default-features = false
offline = true
locked = true
[targets.app]
sources = ["main.vyx"]
deps = ["rustmath"]
'''
    manifest.write_text(config, encoding="utf-8")

    def build(expected: int | None, *, extracted: bool | None = None) -> tuple[Path | None, str]:
        proc = subprocess.run([str(compiler), "build", "--verbose", "--locked", "-j2", "--artifact-file", "artifact.txt"],
                              cwd=root, env=env, capture_output=True, text=True, timeout=300)
        log = proc.stdout + proc.stderr
        assert "forbidden-cmake" not in log and "forbidden-ninja" not in log, log
        if expected is None:
            assert proc.returncode != 0, log
            return None, log
        assert proc.returncode == 0 and "backend=native" in log, log
        if extracted is not None:
            assert ("Building Cargo dependency rustmath" in log) == extracted, log
        product = Path((root / "artifact.txt").read_text(encoding="utf-8").strip())
        assert subprocess.run([product], cwd=root, timeout=30).returncode == expected, log
        return product, log

    app, _ = build(42, extracted=True)
    assert app is not None
    cached = app.parents[1] / "cargo" / "rustmath"
    binding, report, archive, stamp = (cached / n for n in ("bindings.vyx", "build-info.json", "native.a", "inputs.sha256"))
    assert "excluded" not in binding.read_text(encoding="utf-8")
    assert archive.read_bytes()[:8] == b"!<arch>\n"
    assert report.is_file() and stamp.is_file()
    outputs = (binding, report, archive, stamp, app)
    timestamps = [p.stat().st_mtime_ns for p in outputs]
    build(42, extracted=False)
    assert timestamps == [p.stat().st_mtime_ns for p in outputs]

    before = nested.stat()
    nested.write_text("pub fn sum(a:i32,b:i32)->i32 { a+b+1 }\n", encoding="utf-8")
    os.utime(nested, ns=(before.st_atime_ns, before.st_mtime_ns))
    build(43, extracted=True)
    build(43, extracted=False)
    before = archive.stat()
    archive.write_bytes(b"intentionally corrupt archive")
    os.utime(archive, ns=(before.st_atime_ns, before.st_mtime_ns))
    build(43, extracted=True)

    # An attacker or filesystem corruption in an old build-info cannot turn
    # the bitcode filename into a path outside the Cargo dependency cache.
    sentinel = cached.parent / "sentinel.bc"
    sentinel.write_bytes(b"unrelated user data")
    bad = json.loads(report.read_text(encoding="utf-8"))
    bad["bitcode"] = "../sentinel.bc"
    report.write_text(json.dumps(bad), encoding="utf-8")
    build(43, extracted=True)
    assert sentinel.read_bytes() == b"unrelated user data"
    assert json.loads(report.read_text(encoding="utf-8"))["bitcode"] == ""

    nested.write_text('compile_error!("native Cargo intentional fixture failure");', encoding="utf-8")
    _, failure = build(None)
    assert "native Cargo intentional fixture failure" in failure
    assert not stamp.exists(), "failure published a success stamp"
    nested.write_text("pub fn sum(a:i32,b:i32)->i32 { a+b+2 }\n", encoding="utf-8")
    build(44, extracted=True)
    build(44, extracted=False)
    manifest.write_text(config.replace('default-features = false', 'default-features = false\nfeatures = ["bonus"]'), encoding="utf-8")
    build(45, extracted=True)
    build(45, extracted=False)
    print("Native Cargo/DCI offline extraction, feature selection, cache corruption and failure recovery passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="native-cargo-fixture-") as directory:
        verify(Path(directory), args.compiler.resolve(strict=True))
