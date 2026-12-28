"""Build real Cargo dependencies through Vyx.toml and exercise incremental invalidation."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from dci_rust_outputs import SOURCE, cargo_workspace


def verify(root, compiler):
    def run(*command, success=True, env=None):
        process = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=240, env=env)
        log = process.stdout + process.stderr
        assert (process.returncode == 0) == success, (command, process.returncode, log)
        return log

    def build(label, code, *, cargo, options=()):
        start = time.monotonic()
        log = run(compiler, "build", "--verbose", "-j4", "--artifact-file", "product.txt", *options)
        print(f"{label} {time.monotonic() - start:.3f}s", flush=True)
        assert ("Building Cargo dependency" in log) == cargo, log
        product = Path((root / "product.txt").read_text().strip())
        result = subprocess.run([product], capture_output=True, text=True, timeout=30)
        assert result.returncode == code, (label, result.returncode, result.stderr, log)
        return product, log

    manifest = root / "Vyx.toml"
    config = """[project]
name = "client"
default = "app"

[dependencies.rs]
cargo = "cargo workspace/Cargo.toml"
package = "test-producer"
module = "test.parallel"
features = ["outputs"]
default-features = false
offline = true

[targets.app]
sources = ["main.vyx", "local.vyx"]
deps = ["rs"]

[targets.plain]
sources = ["plain.vyx"]
"""
    manifest.write_text(config)
    (root / "plain.vyx").write_text("module plain; fn main()->i32 { return 15; }")
    build("unused Cargo", 15, cargo=False, options=("--target", "plain"))
    manifest.write_text(config.replace("offline = true", 'offline = "yes"'))
    assert "expected boolean for Cargo option" in run(compiler, "metadata", success=False)
    manifest.write_text(config)
    cargo = cargo_workspace(root, run)
    script = cargo.parent / "api/build.rs"
    script.write_text(script.read_text().replace("test_other::run();",
        'println!("cargo:rerun-if-changed=build.rs"); test_other::run();'))
    helper = cargo.parent / "writer/lib.rs"
    helper.write_text(helper.read_text() + "\npub fn revision() -> i32 { 0 }\n")
    api = cargo.parent / "api/lib.rs"
    api.write_text(api.read_text() + "\npub fn revision() -> i32 { writer::revision() }\n")
    main = root / "main.vyx"
    local = root / "local.vyx"
    client = (SOURCE / "rust_parallel_outputs.vyx").read_text()
    client = client.replace("use test.parallel;", "use test.parallel; use util;")
    client = client.replace("return Ok(42);\n}\n\nfn main", "return Ok(42 + revision()?);\n}\n\nfn main")
    client = client.replace("match run() { case Ok(v) => v,", "match run() { case Ok(v) => v + offset(),")
    main.write_text(client)
    local.write_text("module util; pub fn offset()->i32 {return 0;}")
    report = json.loads(run(compiler, "metadata"))
    assert report["packages"][0]["dependencies"]["rs"]["package"] == "test-producer"
    product, _ = build("cold", 42, cargo=True, options=("--locked",))
    work = product.parents[1]
    output = work / "cargo" / "rs"
    expected = [output / path for path in ("api.dcib", "bindings.vyx", "native.a", "build-info.json")]
    bits = list(output.glob("dci-*.bc"))
    assert len(bits) == 1
    assert 'extern "dci"' in expected[1].read_text()
    objects = [work / "vyx/modules/objects" / (name + ".o")
               for name in ("parallel_client", "util", "test.parallel")]
    files = [product, *objects, *bits, *expected]
    stamps = [path.stat().st_mtime_ns for path in files]
    _, log = build("warm", 42, cargo=False, options=("--locked",))
    assert "Compiling" not in log and "Publishing" not in log and "Configuring" not in log, log
    assert stamps == [path.stat().st_mtime_ns for path in files]
    old = local.stat().st_mtime_ns
    local.write_text(local.read_text().replace("return 0", "return 1"))
    os.utime(local, ns=(old, old))
    _, log = build("private edit", 43, cargo=False, options=("--locked",))
    assert "Compiling Vyx module util" in log and "Compiling Vyx module parallel_client" not in log, log
    _, log = build("warm after private edit", 43, cargo=False, options=("--locked",))
    assert "Publishing" not in log and "Compiling" not in log, log
    unchanged = objects[1].stat().st_mtime_ns
    old = helper.stat().st_mtime_ns
    helper.write_text(helper.read_text().replace("revision() -> i32 { 0 }", "revision() -> i32 { 1 }"))
    os.utime(helper, ns=(old, old))
    _, log = build("transitive Cargo edit", 44, cargo=True, options=("--locked",))
    assert objects[1].stat().st_mtime_ns == unchanged, log
    assert "Compiling Vyx module util" not in log, log
    build("warm after Cargo edit", 44, cargo=False, options=("--locked",))
    bits = list(output.glob("dci-*.bc"))
    assert len(bits) == 1 and json.loads(expected[3].read_bytes())["bitcode"] == bits[0].name
    bits[0].unlink()
    build("restore missing bitcode", 44, cargo=True, options=("--locked",))
    assert bits[0].is_file()
    assert not (cargo.parent / "target").exists()

    # A plain Rust ABI export uses the scalar adapter, without member bitcode.
    native = root / "scalar"
    (native / "src").mkdir(parents=True)
    (native / "Cargo.toml").write_text("""[package]
name = "scalar"
version = "0.1.0"
edition = "2021"
[features]
bonus = []
""")
    (native / "src/lib.rs").write_text("""
mod calc;
pub fn add(a:i32,b:i32)->i32 { calc::sum(a,b) + cfg!(feature="bonus") as i32 }
pub fn unused()->i32 { 0 }
""")
    part = native / "src/calc.rs"
    part.write_text("pub fn sum(a:i32,b:i32)->i32 { a+b }")
    config = """[project]
name = "client"
default = "app"
[dependencies.rs]
cargo = "scalar"
offline = true
items = ["add"]
[targets.app]
sources = ["main.vyx"]
deps = ["rs"]
"""
    manifest.write_text(config)
    main.write_text("module client; use rs; fn main()->i32 { return add(20,22); }")
    assert "Cargo.lock" in run(compiler, "build", "--locked", success=False)
    executable, _ = build("scalar", 42, cargo=True)
    output = executable.parents[1] / "cargo/rs"
    assert "unused" not in (output / "bindings.vyx").read_text()
    assert not list(output.glob("dci-*.bc"))
    build("warm scalar", 42, cargo=False)
    config = config.replace('offline = true', 'offline = true\nfeatures = ["bonus"]')
    manifest.write_text(config)
    build("feature selection", 43, cargo=True)
    part.write_text('compile_error!("invalid scalar dependency");')
    assert "invalid scalar dependency" in run(compiler, "build", success=False)
    assert not (output / "inputs.sha256").exists()
    part.write_text("pub fn sum(a:i32,b:i32)->i32 { a+b+1 }")
    build("repair nested Rust module", 44, cargo=True)
    build("warm after repair", 44, cargo=False)

    # Only the new dependency needs extraction. Both static archives must link.
    other = root / "other"
    other.mkdir()
    (other / "Cargo.toml").write_text("""[package]
name = "other"
version = "0.1.0"
edition = "2021"
[lib]
path = "lib.rs"
""")
    (other / "lib.rs").write_text("pub fn twice(x:i32)->i32 { x * 2 }")
    manifest.write_text(config.replace('deps = ["rs"]', 'deps = ["rs", "other"]') + """
[dependencies.other]
cargo = "other"
module = "native.math"
offline = true
""")
    main.write_text("module client; use rs; use native.math; fn main()->i32 { return twice(add(20,22)); }")
    _, log = build("two archives", 88, cargo=True)
    assert "Building Cargo dependency other" in log and "Building Cargo dependency rs" not in log, log
    build("warm two archives", 88, cargo=False)
    manifest.write_text(manifest.read_text().replace("[dependencies.other]", "[build-dependencies.other]"))
    denied = run(compiler, "build", success=False)
    assert "target cannot use build dependency other" in denied, denied


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    options = parser.parse_args()
    os.environ.update(VYX_PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory(prefix="vyx cargo project ") as folder:
        verify(Path(folder), options.compiler.resolve())
