"""Verify native Rust MaybeUninit handoff and rollback, including independent helper crates."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent / "dci"
SDK = SOURCE.parents[1] / "tools" / "dci"
DCI = sys.executable, SDK / "dci.py"


def cargo_workspace(root, run):
    """Two renamed edges with distinct packages exporting the same lib name."""
    manifest = root / "cargo workspace" / "Cargo.toml"
    base = manifest.parent
    base.mkdir()
    manifest.write_text('[workspace]\nresolver="2"\nmembers=["api","relay","writer","other","off"]\n')

    def package(folder, name, library, source, extra=""):
        directory = base / folder
        directory.mkdir()
        (directory / "Cargo.toml").write_text(
            f'[package]\nname="{name}"\nversion="0.1.0"\nedition="2021"\n'
            f'[lib]\nname="{library}"\npath="lib.rs"\n' + extra)
        (directory / "lib.rs").write_text(source)

    package("api", "test-producer", "parallel", (SOURCE / "rust_parallel_outputs.rs").read_text(), """
[dependencies]
writer = { package = "test-relay", path = "../relay", optional = true }
test-off = { path = "../off", optional = true }
[features]
default = ["dep:test-off"]
outputs = ["dep:writer"]
[build-dependencies]
test-other = { path = "../other" }
[dev-dependencies]
test-off = { path = "../off" }
""")
    (base / "api" / "build.rs").write_text("""
fn main() {
    test_other::run();
    std::fs::File::create_new("build-ran").expect("build script ran twice");
}
""")
    package("relay", "test-relay", "writer_impl", """
pub use storage::*;
pub fn direct(slot: &mut std::mem::MaybeUninit<Ticket>, value: i32, lane: i32) {
    slot.write(storage::ticket(value, lane));
}
""", """
[dependencies]
storage = { package = "test-writer", path = "../writer" }
""")
    package("writer", "test-writer", "writer_impl", (SOURCE / "rust_output_helper.rs").read_text())
    package("other", "test-other", "test_other",
            "pub fn run() { let mut slot = std::mem::MaybeUninit::uninit(); slot.write(1); }")
    package("off", "test-off", "test_off", 'compile_error!("disabled dependency built");')
    run("cargo", "generate-lockfile", "--manifest-path", manifest, "--offline")
    return manifest


def verify(root, args, parallel):
    compiler = args.compiler.resolve()
    env = dict(os.environ, VYX_PYTHON="missing", VYX_DCI_DIRECT="missing")

    def run(*command, expected=0, error=""):
        p = subprocess.run(command, cwd=root, text=True, capture_output=True, env=env, timeout=150)
        assert p.returncode == expected and error in p.stderr, (command, p.returncode, p.stdout, p.stderr)
        return p

    target = next(line.split()[1] for line in run(args.rustc, "-vV").stdout.splitlines() if line.startswith("host:"))
    if args.wsl:
        target = "x86_64-unknown-linux-gnu"
        env.update(VYX_TARGET_TRIPLE=target, VYX_TARGET_LAYOUT="64,8,1,2,4,8,4,8,0",
                   VYX_TARGET_FLAGS=f'["--target={target}"]')
    msvc = "msvc" in target
    name = "parallel" if parallel else "outputs"
    source = SOURCE / ("rust_parallel_outputs.rs" if parallel else "rust_outputs.rs")
    flags = ("--target", target, "--edition=2021", "-Cpanic=unwind", "--emit=llvm-ir,link",
             "-Ccodegen-units=1", "-Cno-prepopulate-passes", "-Copt-level=0")
    archive = name + ".lib" if msvc else f"lib{name}.a"
    ir = root / f"{name}.ll"
    provider = ("--provider-rlib", f"lib{name}.rlib")
    inputs = [source, ir, root / provider[1], root / archive]
    dependencies, helpers = (), ()
    if parallel:
        helper = SOURCE / "rust_output_helper.rs"
        run(args.rustc, helper, "--crate-name", "writer", "--crate-type=rlib", *flags)
        dependencies = ("--extern", "writer=libwriter.rlib")
        helpers = ("--helper-rlib", "libwriter.rlib")
        inputs.extend([helper, root / "libwriter.rlib", root / "writer.ll"])
    probe = run(args.rustc, source, "--crate-name", name, "--crate-type=rlib,staticlib",
                "--print=native-static-libs", *flags, *dependencies)
    libs = shlex.split(next(s.split("native-static-libs: ")[1] for s in probe.stderr.splitlines()
                            if "native-static-libs: " in s))
    if msvc:
        libs = [arg for lib in libs for arg in ("-Xlinker", lib)]
    linker = ("wsl.exe", "--exec", "clang") if args.wsl else (args.clang,)

    def exercise(label, level, *source_flags):
        run(compiler, source.with_suffix(".vyx"), *source_flags, "--emit=obj", level, "-o", "client.o")
        exe = label + (".exe" if msvc else "")
        run(*linker, "client.o", "observed.a", *libs, "-o", exe)
        if not msvc:
            assert (root / exe).read_bytes()[:4] == b"\x7fELF"
        command = ("wsl.exe", "--exec", "./" + exe) if args.wsl else (root / exe,)
        run(*command, expected=42)
        print(f"{target} {name} {label} passed")

    def snapshot():
        return [hashlib.sha256(p.read_bytes()).digest() for p in inputs]

    original = snapshot()
    adapter = (*DCI, "adapter", "--language", "rust", source, "--namespace", name, "--compiler", args.rustc,
               "--target", target, "--deny-rejected", "--native-lib-out", "observed.a", "-o", "api.dcib", *helpers)
    if parallel:
        helper_ir = root / "writer.ll"
        saved = helper_ir.read_bytes()
        helper_ir.unlink()
        run(*adapter, *provider, expected=2, error="missing helper LLVM IR")
        helper_ir.write_bytes(saved.replace(b"; ModuleID = 'writer.", b"; ModuleID = 'writer.unrelated."))
        run(*adapter, *provider, expected=2, error="no unique codegen unit for writer")
        helper_ir.write_bytes(saved)
    else:
        saved = ir.read_bytes()
        ir.write_bytes(saved.replace(b"MaybeUninit<T>::write", b"missing_write"))
        run(*adapter, *provider, expected=2, error="observable MaybeUninit::write")
        ir.write_bytes(saved)
    run(*adapter, *provider)
    assert snapshot() == original
    run(*DCI, "validate", "--strict", "api.dcib")
    run(*DCI, "convert", "api.dcib", "--module", "test." + name, "-o", "api.vyx")
    api = (root / "api.vyx").read_text()
    if parallel:
        assert "fn produce(mode: i32, lane: i32) -> Result<(i32,Ticket,Ticket,Ticket),i32>" in api, api
    else:
        assert "fn build(mode: i32) -> Result<(i32,Token,Token,Token),i32>" in api, api
        assert "fn one() -> Result<Token,i32>" in api
        assert "fn mixed(stop: bool) -> Result<(Token,i32,Box_Token,Arc_Token),i32>" in api
        (root / "wrong.vyx").write_text(api.replace("(Token,i32,Box_Token,Arc_Token)", "(Token,i32,Arc_Token,Box_Token)"))
        run(compiler, "wrong.vyx", "--emit=mir", expected=1, error="DCI member signature")
    run(compiler, "api.vyx", "--emit=vyi", "-o", "api.vyi")
    exercise("O0", "-O0", "--module-source", "api.vyx")
    exercise("O2", "-O2", "--interface", "api.vyi")
    run(*linker, "client.o", archive, *libs, "-o", "untracked.exe", expected=1, error="__dci_register_")
    # The adapter can also invoke rustc itself, with the same public bindings.
    run(*adapter)
    exercise("auto", "-O2", "--module-source", "api.vyx")
    assert snapshot() == original
    if parallel:
        # Start with no standalone rlibs, LLVM IR, bindings or previous archive.
        root = root / "cargo-only"
        root.mkdir()
        manifest = cargo_workspace(root, run)
        entry = ("--manifest-path", manifest) if msvc else (manifest,)
        run(*DCI, "adapter", "--language", "rust", *entry, "--package", "test-producer",
            "--features", "outputs", "--no-default-features", "--locked", "--offline",
            "--compiler", args.rustc, "--target", target, "--deny-rejected", "--native-lib-out", "observed.a",
            "--debug-json", "cargo.json", "-o", "api.dcib")
        cargo = json.loads((root / "cargo.json").read_text())["source"]["cargo"]
        assert cargo["features"] == ["outputs"], cargo
        writers = cargo["output_writers"]
        assert len(writers) == 2 and {d["crate_name"] for d in writers} == {"writer_impl"}, cargo
        assert len({d["package_id"] for d in writers}) == 2, writers
        assert (manifest.parent / "api" / "build-ran").is_file()
        assert not (manifest.parent / "target").exists()
        run(*DCI, "validate", "--strict", "api.dcib")
        run(*DCI, "convert", "api.dcib", "--module", "test.parallel", "-o", "api.vyx")
        exercise("cargo-O0", "-O0", "--module-source", "api.vyx")
        run(compiler, "api.vyx", "--emit=vyi", "-o", "api.vyi")
        exercise("cargo-O2", "-O2", "--interface", "api.vyi")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--clang", required=True)
    parser.add_argument("--rustc", required=True)
    parser.add_argument("--wsl", action="store_true", help="cross-compile Linux x86-64, then link and run in WSL")
    options = parser.parse_args()
    for cross_crate in (False, True):
        with tempfile.TemporaryDirectory(prefix="vyx-rust-outputs-") as folder:
            verify(Path(folder), options, cross_crate)
