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
    pub fn new(total:u64, slot:u32) -> Self { Reading { tag:4, total, slot } }
    pub fn producer_rank(&self) -> i32 { (self.total as i32).wrapping_add(self.slot as i32) }
    pub fn advance(&mut self, n:u64) { self.total = self.total.wrapping_add(n); }
    pub fn into_total(self) -> u64 { self.total }
}
impl Stat {
    pub fn pair(sum:i32, count:i32) -> Self { Stat { sum, count } }
    pub fn consume(self, delta:i32) -> i32 { self.sum.wrapping_add(self.count).wrapping_add(delta) }
}
pub fn add(x:i32,y:i32) -> i32 { x.wrapping_add(y) }
pub fn adjust(value:&mut Stat, other:&Stat) { value.sum = value.sum.wrapping_add(other.sum); }
pub fn rotate(s:Stat) -> Stat { Stat { sum:s.count, count:s.sum } }
pub fn narrow(x:u8) -> i8 { x as i8 }
pub fn positive(x:isize) -> bool { x > 0 }
pub fn count(x:usize) -> usize { x.wrapping_add(2) }
pub struct Linear { pub value: i32 }
impl Linear {
    pub fn new(value:i32) -> Self { Self { value } }
    pub fn finish(self) -> i32 { self.value }
}
pub fn forward(x:Linear) -> Linear { x }
#[derive(Clone, Copy)]
pub struct Wide { pub a:i64, pub b:i64, pub c:i64 }
impl Wide {
    pub fn shifted(self, n:i64) -> Self { Self { a:self.a.wrapping_add(n), ..self } }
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
            "--target", target, "--namespace", "provider", "--compiler-arg=-Clink-dead-code",
            "--compiler-arg=-Copt-level=2", "-o", "provider.dcib")
        converted = run(*DCI, "convert", "provider.dcib", "--module", "native.records", "-o", "records.vyx")
        assert "provider.Private" in converted.stderr, converted.stderr
        run(*DCI, "validate", "--strict", "provider.dcib")
        api = (root / "records.vyx").read_text()
        assert "pub fn producer_rank(&self)" in api and "fn into_total(self)" in api, (api, converted.stderr)
        assert "pub fn new(" in api and "pub fn advance(&mut self" in api, api
        for old, new in [("producer_rank(&self)", "producer_rank(&mut self)"),
                         ("into_total(self)", "into_total(&self)"), ("value: &mut Stat", "value: &Stat")]:
            assert old in api
            (root / "wrong.vyx").write_text(api.replace(old, new))
            rejected = run(compiler, "wrong.vyx", "--emit=mir", "-o", "wrong.mir", expected=1)
            assert "measured DCI signature" in rejected.stderr, rejected.stderr
        run(args.rustc, "provider.rs", "--crate-type=lib", "--target", target,
            "-Cpanic=abort", "-Copt-level=2", "-Clink-dead-code", "--emit=obj", "-o", "provider.o")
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
fn duplicate<T>(x:T)->T where T:Copy { let other=x; return x; }
fn main() -> i32 {
    var s = make_stat(10, 3);
    s.grow(4);
    if (s.weighted() != 42 || read_rank(&s) != 17) { return 1; }
    var r = Reading { tag: 4, total: 32, slot: 6 };
    if (r[0] != 4 || r[1] != 6 || r.peek() != 4 || read_rank(&r) != 38) { return 2; }
    if (r.bump() != 42 || r.total != 38 || read_rank(&r) != 44) { return 3; }
    if (r.producer_rank() != 44 || add(17,25) != 42 || narrow(255u8) != -1i8) { return 4; }
    var native = Reading::new(11, 3);
    native.advance(31);
    if (native.producer_rank() != 45 || native.into_total() != 42) { return 5; }
    var a = Stat::pair(7, 9);
    let b = rotate(Stat::pair(1, 20));
    adjust(&mut a, &b);
    if (a.consume(6) != 42) { return 6; }
    if (a.consume(6) != 42 || !positive(1isize) || count(40usize) != 42) { return 7; }
    let ticket = Linear::new(42);
    if (forward(ticket).finish() != 42) { return 8; }
    let wide = Wide {a: 40, b: 2, c: 3};
    let shifted = duplicate(wide).shifted(2);
    if (shifted.a != 42 || shifted.b != 2 || shifted.c != 3 || wide.a != 40) { return 9; }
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
        for body, message in (
            ("let x=Linear::new(42); x.finish(); return x.finish();", "moved"),
            ("let x=Linear::new(42); forward(x); return x.finish();", "moved"),
            ("let x=Linear::new(42); let r=&x; return r.finish();", "non-Copy"),
            ("let p=(Linear::new(42), 1); p.0.finish(); return p.0.finish();", "moved"),
            ("return duplicate(Linear::new(42)).finish();", "does not implement required trait"),
        ):
            (root / "bad.vyx").write_text("module bad; use native.records; "
                                          "fn duplicate<T>(x:T)->T where T:Copy { return x; } fn f()->i32{" + body + "}")
            bad = run(compiler, "bad.vyx", "--interface", "records.vyi", "--emit=mir", expected=1)
            assert message in bad.stderr, bad.stderr
        (root / "provider.dcib").unlink()
        run(root / "app.exe", expected=42)


if __name__ == "__main__":
    main()
