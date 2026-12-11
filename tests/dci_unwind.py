"""Throw the original C++ object across nested Vyx frames and observe reverse cleanup."""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

DCI_TOOL = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--clang", required=True)
    args = parser.parse_args()
    triple = subprocess.check_output([args.clang, "-dumpmachine"], text=True).strip()
    compiler = args.compiler.resolve()
    abi = "dci.eh.msvc-cxx.v1" if os.name == "nt" else "dci.eh.itanium-cxx.v1"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def run(*command, status=0):
            p = subprocess.run(command, cwd=root, capture_output=True, text=True,
                               env=dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-dci-tools"))
            assert p.returncode == status, (command, p.stdout, p.stderr)
            return p

        (root/"api.hpp").write_text('extern "C" int risky(int);', encoding="utf8")
        run(*DCI_TOOL, "adapter", "--language", "cpp", "api.hpp", "--toolchain", "clang",
            "--compiler", args.clang, "--target", triple, "--extractor", args.clang, "--boundary", "shared_abi", "-o", "api.dcib")
        (root/"probe.vyx").write_text('''module probe;
@[dci_import("api.dcib")] extern "dci" { fn risky(n:i32) -> i32; }
extern "C" { fn note(n:i32) -> void; }
struct Guard { digit: i32 }
impl Guard { fn drop(&mut self) -> void { note(self.digit); } }
fn inner(n:i32) -> i32 {
    let a = Guard {digit:2}; let b = Guard {digit:3}; return risky(n);
}
@[dci_export(symbol="probe_enter")] pub fn enter(n:i32) -> i32 {
    let a = Guard {digit:1}; let f: fn(i32)->i32 = inner; return f(n);
}
@[dci_export(symbol="probe_retry")] pub fn retry(n:i32) -> i32 {
    static let value = risky(n);
    return value;
}''', encoding="utf8")
        (root/"caller.cpp").write_text('''struct Error { int value; };
static int trace;
extern "C" void note(int n) { trace = trace*10+n; }
extern "C" int risky(int n) { if(n) throw Error{42}; return 9; }
extern "C" int probe_enter(int);
extern "C" int probe_retry(int);
int main() {
    if(probe_enter(0)!=9 || trace!=321) return 1;
    trace=0;
    try { probe_enter(1); return 2; }
    catch(const Error& e) { if(trace!=321 || e.value!=42) return 3; }
    try { probe_retry(1); return 4; }
    catch(const Error& e) { if(e.value!=42) return 5; }
    if(probe_retry(0)!=9 || probe_retry(1)!=9) return 6;
    return 42;
}''', encoding="utf8")
        run(compiler, "probe.vyx", "--emit=obj", "-o", "invalid.o", status=1)
        run(compiler, "probe.vyx", "--dci-unwind", abi, "--emit=obj", "-o", "probe.o")
        run(compiler, "probe.vyx", "--dci-unwind", abi, "--emit=dcib", "-o", "probe.dcib")
        run(*DCI_TOOL, "validate", "--strict", "probe.dcib")
        run(compiler, "probe.vyx", "--dci-unwind", abi, "--emit=vyi", "-o", "probe.vyi")
        (root/"client.vyx").write_text("use probe; fn main()->i32 {return enter(0);}", encoding="utf8")
        assert "shared unwind" in run(compiler, "client.vyx", "--interface", "probe.vyi", status=1).stderr
        run(args.clang, "--driver-mode=g++", "-fexceptions", "probe.o", "caller.cpp",
            compiler.parent/"vyx_runtime.a", "-o", "app.exe")
        p = subprocess.run([root / "app.exe"], cwd=root, capture_output=True, text=True, timeout=10)
        assert p.returncode == 42, (p.returncode, p.stdout, p.stderr)


if __name__ == "__main__":
    main()
