"""Rustc owns the payload and unwind. Link a separately built provider into two Vyx consumers."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

SDK = Path(__file__).resolve().parents[1] / "tools" / "dci"
sys.path.insert(0, str(SDK))
import dcib

DCI = sys.executable, SDK / "dci.py"
SOURCE = Path(__file__).resolve().parent / "dci"


def verify(root, args):
    compiler = args.compiler.resolve()

    def run(*command, expected=0, error=""):
        p = subprocess.run(command, cwd=root, text=True, capture_output=True,
                           env=dict(os.environ, VYX_PYTHON="missing", VYX_DCI_DIRECT="missing"))
        assert p.returncode == expected and error in p.stderr, (command, p.returncode, p.stdout, p.stderr)
        return p

    target = next(line.split()[1] for line in run(args.rustc, "-vV").stdout.splitlines() if line.startswith("host:"))
    msvc = "msvc" in target
    archive = "owners.lib" if msvc else "libowners.a"
    source = SOURCE / "ownership.rs"
    original = source.read_bytes()
    probe = run(args.rustc, source, "--crate-name", "owners", "--edition=2021", "--crate-type=rlib,staticlib",
                "-Cpanic=unwind", "--print=native-static-libs", "--emit=link")
    libs = shlex.split(next(s.split("native-static-libs: ")[1] for s in probe.stderr.splitlines()
                            if "native-static-libs: " in s))
    if msvc:
        libs = [arg for lib in libs for arg in ("-Xlinker", lib)]
    run(*DCI, "adapter", "--language", "rust", source, "--namespace", "owners", "--compiler", args.rustc,
        "--target", target, "--provider-rlib", "libowners.rlib", "--deny-rejected", "-o", "api.dcib")
    run(*DCI, "validate", "--strict", "api.dcib")
    run(*DCI, "convert", "api.dcib", "--module", "test.owners", "-o", "api.vyx")
    api = (root / "api.vyx").read_text()
    assert "fn take(self)" in api and "fn share(x: &Arc_Owned)" in api and "fn from_box(x: Box_Owned)" in api
    run(compiler, "api.vyx", "--emit=vyi", "-o", "api.vyi")
    for level, inputs in (("O0", ("--module-source", "api.vyx")), ("O2", ("--interface", "api.vyi"))):
        run(compiler, SOURCE / "rust_ownership.vyx", *inputs, "--emit=obj", "-" + level, "-o", "client.o")
        assert b"__dci_expr_" not in (root / "client.o").read_bytes()
        run(args.clang, "client.o", archive, compiler.parent / "vyx_runtime.a", *libs, "-o", level + ".exe")
    for ty, body in [("Owned", "x.take()?; return x.read();"), ("Owned", "consume(x)?; return x.read();"),
                     ("Box_Owned", "from_box(x)?; return from_box(x);")]:
        (root / "bad.vyx").write_text(f"module bad; use test.owners; fn bad(x:{ty})->Result<i32,i32>{{{body}}}")
        run(compiler, "bad.vyx", "--interface", "api.vyi", "--emit=mir", expected=1, error="moved")
    for before, after in (("take(self)", "take(&self)"), ("x: Box_Owned", "x: &Box_Owned")):
        (root / "bad.vyx").write_text(api.replace(before, after))
        run(compiler, "bad.vyx", "--emit=mir", expected=1, error="DCI member signature")
    contract = root / "api.dcib"
    doc = dcib.decode(contract.read_bytes())
    share = next(op for op in doc["exports"]["operations"] if op["name"] == "share")
    share["params"][0]["ownership"] = "borrow"
    contract.write_bytes(dcib.encode(doc))
    run(*DCI, "validate", "--strict", "api.dcib", expected=1, error="ownership")
    run(compiler, "api.vyx", "--emit=mir", expected=1, error="DCI member signature")
    assert source.read_bytes() == original
    for path in (contract, root / doc["member_code"]["file"], root / archive, root / "libowners.rlib"):
        path.unlink()
    for level in ("O0", "O2"):
        run(root / (level + ".exe"), expected=42)

    # A private representation exposes only its methods. It need not have
    # an explicit Drop impl or a lifecycle annotation to qualify as an owner.
    (root / "vault.rs").write_text("""
pub struct Vault { secret: i32 }
impl Vault {
    pub fn new(secret: i32) -> Self { Self { secret } }
    pub fn read(&self) -> i32 { self.secret }
    pub fn finish(mut self, n: i32) -> i32 { self.secret += n; self.secret }
}
""")
    run(*DCI, "adapter", "--language", "rust", "vault.rs", "--compiler", args.rustc,
        "--target", target, "--native-lib-out", "vault.a", "--deny-rejected", "-o", "vault.dcib")
    run(*DCI, "convert", "vault.dcib", "--module", "test.vault", "-o", "vault.vyx")
    assert "pub secret" not in (root / "vault.vyx").read_text()
    (root / "vault_client.vyx").write_text("""module app;
use test.vault;
fn run() -> Result<i32,i32> {
    let x = Vault::new(40)?;
    if (x.read()? != 40) { return Err(1); }
    return x.finish(2);
}
fn main() -> i32 { return match run() { case Ok(v) => v, case Err(e) => e }; }
""")
    run(compiler, "vault_client.vyx", "--module-source", "vault.vyx", "--emit=obj", "-o", "vault.o")
    run(args.clang, "vault.o", "vault.a", compiler.parent / "vyx_runtime.a", *libs, "-o", "vault.exe")
    run(root / "vault.exe", expected=42)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--clang", required=True)
    parser.add_argument("--rustc", required=True)
    with tempfile.TemporaryDirectory(prefix="vyx-rust-ownership-") as folder:
        verify(Path(folder), parser.parse_args())
