"""Verify native Rust MaybeUninit output handoff and reverse completion-order rollback."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent / "dci"
SDK = SOURCE.parents[1] / "tools" / "dci"
DCI = sys.executable, SDK / "dci.py"


def verify(root, args):
    compiler = args.compiler.resolve()

    def run(*command, expected=0, error=""):
        p = subprocess.run(command, cwd=root, text=True, capture_output=True,
                           env=dict(os.environ, VYX_PYTHON="missing", VYX_DCI_DIRECT="missing"))
        assert p.returncode == expected and error in p.stderr, (command, p.returncode, p.stdout, p.stderr)
        return p

    target = next(line.split()[1] for line in run(args.rustc, "-vV").stdout.splitlines() if line.startswith("host:"))
    msvc = "msvc" in target
    source = SOURCE / "rust_outputs.rs"
    probe = run(args.rustc, source, "--crate-name", "outputs", "--edition=2021", "--crate-type=rlib,staticlib",
                "-Cpanic=unwind", "--print=native-static-libs", "--emit=llvm-ir,link",
                "-Ccodegen-units=1", "-Cno-prepopulate-passes", "-Copt-level=0")
    libs = shlex.split(next(s.split("native-static-libs: ")[1] for s in probe.stderr.splitlines()
                            if "native-static-libs: " in s))
    if msvc:
        libs = [arg for lib in libs for arg in ("-Xlinker", lib)]
    archive = "outputs.lib" if msvc else "liboutputs.a"
    inputs = [source, root / "outputs.ll", root / "liboutputs.rlib", root / archive]
    original = {p: p.read_bytes() for p in inputs}
    adapter = (*DCI, "adapter", "--language", "rust", source, "--namespace", "outputs", "--compiler", args.rustc,
               "--target", target, "--deny-rejected", "--native-lib-out", "observed.a", "-o", "api.dcib")
    ir = root / "outputs.ll"
    ir.write_bytes(original[ir].replace(b"MaybeUninit<T>::write", b"missing_write"))
    run(*adapter, "--provider-rlib", "liboutputs.rlib", expected=2, error="observable MaybeUninit::write")
    ir.write_bytes(original[ir])
    run(*adapter, "--provider-rlib", "liboutputs.rlib")
    assert all(p.read_bytes() == data for p, data in original.items())
    run(*DCI, "validate", "--strict", "api.dcib")
    run(*DCI, "convert", "api.dcib", "--module", "test.outputs", "-o", "api.vyx")
    api = (root / "api.vyx").read_text()
    assert "fn build(mode: i32) -> Result<(i32,Token,Token,Token),i32>" in api, api
    assert "fn one() -> Result<Token,i32>" in api
    assert "fn mixed(stop: bool) -> Result<(Token,i32,Box_Token,Arc_Token),i32>" in api
    (root / "wrong.vyx").write_text(api.replace("(Token,i32,Box_Token,Arc_Token)", "(Token,i32,Arc_Token,Box_Token)"))
    run(compiler, "wrong.vyx", "--emit=mir", expected=1, error="DCI member signature")
    run(compiler, "api.vyx", "--emit=vyi", "-o", "api.vyi")
    for level, flags in (("O0", ("--module-source", "api.vyx")), ("O2", ("--interface", "api.vyi"))):
        run(compiler, SOURCE / "rust_outputs.vyx", *flags, "--emit=obj", "-" + level, "-o", "client.o")
        run(args.clang, "client.o", "observed.a", compiler.parent / "vyx_runtime.a", *libs, "-o", level + ".exe")
        run(root / (level + ".exe"), expected=42)
    run(args.clang, "client.o", archive, compiler.parent / "vyx_runtime.a", *libs,
        "-o", "untracked.exe", expected=1, error="__dci_swap_")
    # The adapter can also invoke rustc itself, with the same public bindings.
    run(*adapter)
    run(compiler, SOURCE / "rust_outputs.vyx", "--module-source", "api.vyx", "--emit=obj", "-O2", "-o", "auto.o")
    run(args.clang, "auto.o", "observed.a", compiler.parent / "vyx_runtime.a", *libs, "-o", "auto.exe")
    run(root / "auto.exe", expected=42)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--clang", required=True)
    parser.add_argument("--rustc", required=True)
    with tempfile.TemporaryDirectory(prefix="vyx-rust-outputs-") as folder:
        verify(Path(folder), parser.parse_args())
