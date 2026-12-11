"""Extend measured Rust records with Vyx methods in a separate module."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DCI = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--clang", required=True)
    parser.add_argument("--rustc", required=True)
    parser.add_argument("--target")
    args = parser.parse_args()
    compiler = args.compiler.resolve()
    target = args.target or next(
        line.removeprefix("host: ") for line in subprocess.check_output([args.rustc, "-vV"], text=True).splitlines()
        if line.startswith("host: ")
    )
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)

        def run(*command, expected=0):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                    env=dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-dci-tools"))
            assert result.returncode == expected, (command, result.returncode, result.stdout, result.stderr)
            return result

        (root / "provider.rs").write_text("""#![no_std]
use core::ffi::c_void;
#[repr(C)]
#[derive(Clone, Copy)]
pub struct Stat { pub sum: i32, pub count: i32 }
#[derive(Clone, Copy)]
pub struct Reading { pub tag: u8, pub total: u64, pub slot: u32 }
impl Reading {
    pub fn producer_rank(&self) -> i32 { (self.total as i32).wrapping_add(self.slot as i32) }
}
pub struct Private { hidden: i32 }
#[no_mangle]
pub extern "C" fn make_stat(sum: i32, count: i32) -> Stat { Stat { sum, count } }
#[no_mangle]
pub extern "C" fn native_score(s: Stat) -> i32 { s.sum.wrapping_mul(s.count) }
#[no_mangle]
pub unsafe extern "C" fn bump_reading(ptr: *mut c_void) -> i32 {
    let r = &mut *(ptr as *mut Reading);
    r.total = r.total.wrapping_add(r.slot as u64);
    r.producer_rank().wrapping_sub(r.slot as i32).wrapping_add(r.tag as i32)
}
#[no_mangle]
pub unsafe extern "C" fn read_tag(ptr: *const u8) -> i32 {
    (*(ptr as *const Reading)).tag as i32
}
""", encoding="utf8")
        run(*DCI, "adapter", "--language", "rust", "provider.rs", "--compiler", args.rustc,
            "--target", target, "--namespace", "provider", "-o", "provider.dcib")
        converted = run(*DCI, "convert", "provider.dcib", "--module", "native.records", "-o", "records.vyx")
        assert "provider.Private" in converted.stderr, converted.stderr
        assert "Reading::producer_rank: native Rust member requires a producer binding" in converted.stderr, converted.stderr
        run(args.rustc, "provider.rs", "--crate-type=lib", "--target", target,
            "-Cpanic=abort", "-Copt-level=2", "--emit=obj", "-o", "provider.o")
        (root / "extensions.vyx").write_text("""module native.extensions;
use native.records;
pub trait Rank { fn rank(&self) -> i32; }
impl Rank for Stat { fn rank(&self) -> i32 { return self.sum + self.count; } }
impl Rank for Reading { fn rank(&self) -> i32 { return self.total as i32 + self.slot as i32; } }
impl Stat {
    pub fn grow(&mut self, n: i32) -> void { self.sum += n; }
    pub fn weighted(&self) -> i32 { return native_score(Stat { sum: self.sum, count: self.count }); }
}
impl Reading {
    pub fn index(&self, slot: i32) -> i32 {
        if (slot == 0) { return self.tag as i32; }
        return self.slot as i32;
    }
    pub fn bump(&mut self) -> i32 { return bump_reading(ptr_from_ref(self) as rawptr); }
    pub fn peek(&self) -> i32 { return read_tag((ptr_from_ref(self) as rawptr) as *u8); }
}
pub fn read_rank(value: &dyn Rank) -> i32 { return value.rank(); }
""", encoding="utf8")
        (root / "main.vyx").write_text("""module client;
use native.records;
use native.extensions;
fn main() -> i32 {
    var s = make_stat(10, 3);
    s.grow(4);
    if (s.weighted() != 42 || read_rank(&s) != 17) { return 1; }
    var r = Reading { tag: 4, total: 32, slot: 6 };
    if (r[0] != 4 || r[1] != 6 || r.peek() != 4 || read_rank(&r) != 38) { return 2; }
    if (r.bump() != 42 || r.total != 38 || read_rank(&r) != 44) { return 3; }
    return 42;
}
""", encoding="utf8")
        for module, imports in (("records", []), ("extensions", ["--interface", "records.vyi"])):
            run(compiler, f"{module}.vyx", *imports, "--emit=vyi", "-o", f"{module}.vyi")
            run(compiler, f"{module}.vyx", *imports, "--emit=obj", "-o", f"{module}.o")
        run(compiler, "main.vyx", "--interface", "records.vyi", "--interface", "extensions.vyi",
            "--emit=obj", "-o", "main.o")
        run(args.clang, "provider.o", "records.o", "extensions.o", "main.o",
            compiler.parent / "vyx_runtime.a", "-o", "app.exe")
        (root / "invalid.vyx").write_text("""module invalid;
use native.records;
impl Reading { fn drop(&mut self) -> void {} }
""", encoding="utf8")
        rejected = run(compiler, "invalid.vyx", "--interface", "records.vyi", "--emit=vyi", "-o", "invalid.vyi", expected=1)
        assert "cannot add a destructor to a DCI record" in rejected.stderr, rejected.stderr
        (root / "provider.dcib").unlink()
        run(root / "app.exe", expected=42)


if __name__ == "__main__":
    main()
