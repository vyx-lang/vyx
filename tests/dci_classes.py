"""Exercise C++ virtual dispatch, a Vyx override, and transfers in both directions."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DCI_TOOL = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--clang", required=True)
    args = parser.parse_args()
    triple = subprocess.check_output([args.clang, "-dumpmachine"], text=True).strip()
    compiler = args.compiler.resolve()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        def run(*command, expected=0):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                    env=dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-dci-tools"))
            assert result.returncode == expected, (command, result.returncode, result.stdout, result.stderr)
            return result
        def write(name, source):
            (root/name).write_text(source, encoding="utf8")
        write("classes.hpp", '''#pragma once
class Left { public: virtual ~Left() noexcept; virtual int left() const noexcept; };
class Meter { public: Meter(int n) noexcept; virtual ~Meter() noexcept;
    virtual int value(int n) const noexcept;
    virtual void bump(int n) noexcept;
    int drive(int n) noexcept;
};
class Dual : public Left, public Meter { public: Dual(int n) noexcept; };
class Chunk { public: ~Chunk() noexcept; int read() const noexcept; };
extern "C" Chunk* acquire(int n) noexcept;
extern "C" void recycle(Chunk* p) noexcept;
extern "C" int finish(Chunk* p) noexcept;
/* dci-ownership
{"acquire(int)":{"return":"owned"}, "recycle(Chunk*)":{"parameters":{"0":"move"}},
 "finish(Chunk*)":{"parameters":{"0":"move"}}}
dci-ownership-end */''')
        write("classes.cpp", '''#include "classes.hpp"
#include <new>
int destroyed, override_destroyed;
bool fail_next_allocation;
void* operator new(std::size_t n, const std::nothrow_t&) noexcept {
    if (fail_next_allocation) { fail_next_allocation = false; return nullptr; }
    try { return ::operator new(n); } catch (...) { return nullptr; }
}
Left::~Left() noexcept = default;
int Left::left() const noexcept { return 1; }
Meter::Meter(int) noexcept {}
Meter::~Meter() noexcept { ++destroyed; }
int Meter::value(int n) const noexcept { return n+1; }
void Meter::bump(int) noexcept {}
int Meter::drive(int n) noexcept { bump(n); return value(2); }
Dual::Dual(int n) noexcept : Meter(n) {}
Chunk::~Chunk() noexcept { ++destroyed; }
int Chunk::read() const noexcept { return 5; }
extern "C" Chunk* acquire(int n) noexcept { return n ? new Chunk : nullptr; }
extern "C" void recycle(Chunk* p) noexcept { delete p; }
extern "C" int finish(Chunk* p) noexcept { int n=p->read(); delete p; return n; }
extern "C" int drops() {return destroyed;}
extern "C" void override_drop() {++override_destroyed;}
extern "C" int override_drops() {return override_destroyed;}
extern "C" void fail_override_allocation() {fail_next_allocation = true;}
''')
        run(*DCI_TOOL, "adapter", "--language", "cpp", "classes.hpp", "--toolchain", "clang",
            "--compiler", args.clang, "--target", triple, "--extractor", args.clang, "--boundary", "shared_abi", "-o", "classes.dcib")
        bindings = ["class-stub","classes.dcib","--header","classes.hpp","--compiler",args.clang,
                    "--class","Meter","--class","Dual","--class","Chunk","--resource","Chunk=recycle",
                    "--override","Meter.value=vyx_callback","--virtual","Dual.value","--virtual","Dual.bump",
                    "--module","binding","--output-dir","out"]
        run(*DCI_TOOL, *bindings)
        write("main.vyx", '''module Test; use binding;
extern "C" {
    fn drops() -> i32;
    fn override_drop() -> void;
    fn override_drops() -> i32;
    fn fail_override_allocation() -> void;
}
@[dci_export(symbol="vyx_callback")] pub fn callback(n: i32) -> i32 { return n + 10; }
class Stateful : DualOverrides {
    total: i32;
    label: String;
    override fn value(&self, n: i32) -> i32 { return self.total + n + str_len(self.label.as_str()); }
    override fn bump(&mut self, n: i32) -> void { self.total += n; }
    fn drop(&mut self) -> void { override_drop(); }
}
fn check_overrides() -> Option<i32> {
    let before = override_drops();
    var first = override_Dual_with(Stateful { total: 4, label: String::from("abc") }, 0)?;
    var second = override_Dual_with(Stateful { total: 27, label: String::from("xy") }, 0)?;
    if (first.drive(3) != 12 || second.drive(11) != 42) { return Some(7); }
    if (first.value(1) != 11 || second.value(1) != 41 || override_drops() != before) { return Some(8); }
    return Some(42);
}
fn main() -> i32 {
    fail_override_allocation();
    let failure = override_Dual_with(Stateful { total: 0, label: String::new() }, 0);
    if (!(match failure { case None => true, default => false }) || override_drops() != 1) { return 11; }
    let code = match check_overrides() { case Some(n) => n, case None => 9 };
    if (code != 42) { return code; }
    if (override_drops() != 3) { return 10; }
    { let x = new_Dual(1); if (x.value(6) + x.left() != 8) { return 1; } }
    { let x = override_Meter(2); if (x.value(5) != 15) { return 2; } }
    let c = acquire(1);
    let result = match c { case MaybeChunk::Some(x) => finish(x), default => -1, };
    if (result != 5) { return 3; }
    { let unused = acquire(1); }
    let empty = acquire(0);
    let no_value = match empty { case MaybeChunk::None => true, default => false, };
    if (!no_value) { return 5; }
    if (drops() != 6) {return 6;} return 42;
}''')
        run(compiler, "out/binding.vyx", "--emit=vyi", "-o", "binding.vyi")
        run(compiler, "out/binding.vyx", "--emit=obj", "-o", "binding.o")
        run(compiler, "main.vyx", "--interface", "binding.vyi", "--emit=obj", "-o", "main.o")
        run(args.clang, "--driver-mode=g++", "classes.cpp", "binding.o", "main.o",
            *sorted((root/"out").glob("*.o")), compiler.parent / "vyx_runtime.a", "-o", "app.exe")
        run(root/"app.exe", expected=42)
        source = (root/"main.vyx").read_text() + "\nfn twice(x: Chunk) -> i32 { finish(x); return finish(x); }"
        write("bad.vyx", source)
        assert "moved" in run(compiler, "bad.vyx", "--interface", "binding.vyi", expected=1).stderr
        write("missing.vyx", """module invalid; use binding;
class Missing : DualOverrides {
    override fn value(&self, n: i32) -> i32 { return n; }
}""")
        assert "missing override for trait method bump" in run(
            compiler, "missing.vyx", "--interface", "binding.vyi", expected=1).stderr
        assert "non-overridable" in run(*DCI_TOOL, *bindings, "--virtual", "Meter.drive", expected=2).stderr


if __name__ == "__main__":
    main()

