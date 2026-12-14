"""Verify native Rust MaybeUninit handoff and rollback, including independent helper crates."""
import argparse
import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent / "dci"
SDK = SOURCE.parents[1] / "tools" / "dci"
DCI = sys.executable, SDK / "dci.py"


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
