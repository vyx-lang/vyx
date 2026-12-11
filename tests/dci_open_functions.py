"""Resolve Vyx open calls from a published interface and link each producer."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

DCI_TOOL = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")

def verify(args, root):
    env = dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-dci-tools")

    def run(*command, expected=0):
        result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
        assert result.returncode == expected, (command, result.returncode, result.stdout, result.stderr)
        return result

    def write(name, contents):
        (root / name).write_text(contents, encoding="utf8")

    compiler = str(Path(args.compiler).resolve())
    write("provider.vyx", """module interface_api;
@[dci_open("twice")] pub fn twice<T>(x:T)->T;
@[dci_open("math.Pair")] pub struct Pair<T> { pub first:T, pub second:T, pub extra:i64, pub last:i64 }
@[dci_open("math.Boxed")] pub struct Boxed<T> { pub value:T }
@[dci_open("math.Pair.sum")] pub fn total<T>(pair:&Pair<T>)->T;
@[dci_open("math.Pair.set")] pub fn update<T>(pair:&mut Pair<T>, next:T)->void;
@[dci_open("math.same")] pub fn identity<T>(value:T)->T;
@[dci_open("math.make")] pub fn make<T>(first:T,second:T)->Pair<T>;
""")
    legacy_client = """module client; use interface_api;
fn relay<T>(x:T)->T { return twice(x); }
fn main()->i32 {
    if (twice::<i64>(3) != 6) { return 1; }
    var pair: Pair<i32> = identity(make(relay::<i32>(10), 0));
    let boxed = identity(Boxed<Pair<i32>> { value: pair });
    if (boxed.value.first != 20) { return 2; }
    update::<i32>(&mut pair, twice::<i32>(11));
    return total::<i32>(&pair);
}"""
    write("client.vyx", legacy_client)
    run(compiler, "provider.vyx", "--emit=vyi", "-o", "legacy.vyi")
    run(compiler, "client.vyx", "--interface", "legacy.vyi", "--emit=dci-requests", "-o", "legacy.requests")

    write("layouts.vyx", 'export "dci" { pub fn describe() -> i32 { return 0; } }')
    run(compiler, "layouts.vyx", "--emit=dcib", "-o", "layouts.dcib")
    contract_file = root / "layouts.dcib"
    binding = """module interface_api;
@[dcib_import("layouts.dcib")]
extern "dci" {
    public math.Pair<T> {
        pub first:T, pub second:T, pub extra:i64, pub last:i64
        @[dci_open("sum")] pub fn total(&self)->T;
        @[dci_open("math.Pair.set")] pub fn update(&mut self, next:T)->void;
        pub fn convert<U>(&self, value:U)->U;
    }
    public math.Boxed<T> {
        pub value:T,
        pub fn copied(&self)->T;
    }
    pub fn twice<T>(x:T)->T;
    @[dci_open("math.same")] pub fn identity<T>(value:T)->T;
    @[dci_open("math.make")] pub fn make<T>(first:T,second:T)->Pair<T>;
}
"""
    write("provider.vyx", binding)
    write("client.vyx", legacy_client.replace("Boxed<Pair<i32>>", "Boxed")
          .replace("boxed.value.first", "boxed.copied().first")
          .replace("update::<i32>(&mut pair, twice::<i32>(11));", "pair.update(twice::<i32>(11));")
          .replace("return total::<i32>(&pair);", "if (pair.convert(7i64) != 7i64) { return 3; }\n    return pair.total();"))
    run(compiler, "provider.vyx", "--emit=vyi", "-o", "module.vyi")
    published = (root / "module.vyi").read_text(encoding="utf-8")
    assert "public math.Pair<T> {" in published and "pub fn total(&self)->T;" in published, published
    client = [compiler, "client.vyx", "--interface", "module.vyi"]
    run(*client, "--emit=dci-requests", "-o", "requests")
    rows = (root / "requests").read_text().splitlines()
    old_rows = (root / "legacy.requests").read_text().splitlines()
    assert {row for row in old_rows if row.startswith("@layout\t")} == {row for row in rows if row.startswith("@layout\t")}, rows
    calls = [row.split("\t") for row in rows if row.startswith("twice\t")]
    assert {cols[2] for cols in calls} == {"i32", "i64"}, rows
    members = {cols[0]: cols[2] for cols in (row.split("\t") for row in rows) if cols[-1] == "member"}
    assert members == {"math.Pair.sum": "", "math.Pair.set": "", "math.Pair.convert": "i64", "math.Boxed.copied": ""}, rows
    run(*client, "--emit=obj", "-o", "client.o")
    write("immutable.vyx", "module client; use interface_api; fn bad(pair: &Pair<i32>)->void { pair.update(1); }")
    assert "mutable" in run(compiler, "immutable.vyx", "--interface", "module.vyi", expected=1).stderr
    write("mismatch.vyi", published.replace("pub first:T, pub second:T", "pub second:T, pub first:T"))
    run(compiler, "client.vyx", "--interface", "mismatch.vyi", "--emit=dci-requests", "-o", "mismatch.requests")
    contract_file.rename(contract_file.with_suffix(".saved"))
    command = [*DCI_TOOL, "close-functions", "--requests", "requests", "--requests", "requests"]
    triple = run(args.clang, "-dumpmachine").stdout.strip()
    header = """template<class T> T twice(T x) { return x+x; }
namespace math {
template<class T> struct Boxed { T value; T copied() const { return value; } };
template<class T> struct Pair { T first, second; __INT64_TYPE__ extra, last;
    T sum() const { return first + second; }
    void set(T n) { second = n; }
    template<class U> U convert(U value) const { return value; }
};
template<class T> Pair<T> make(T first,T second) { return {first,second}; }
template<class T> T same(T value) { return value; }
}"""
    write("provider.hpp", header)
    cpp = [*command, "--lang", "cpp", "--compiler", args.clang, "--provider", "provider.hpp",
           "--target", triple, "-o", "bridge.o"]
    # Manifests from independent consumers may arrive before their dependencies.
    nested = next(row for row in rows if row.startswith("@layout\t") and "val:" in row)
    leaf = next(row for row in rows if row.startswith("@layout\t") and "val:" not in row)
    write("requests", "\n".join(row for row in rows if row != leaf))
    assert "missing layout" in run(*cpp, expected=2).stderr
    key = nested.split("\t")[1]
    write("requests", "\n".join([leaf, nested.replace("val:" + leaf.split("\t")[1], "val:" + key)]))
    assert "cyclic open DCI layouts" in run(*cpp, expected=2).stderr
    write("requests", "\n".join([nested, *(row for row in rows if row != nested)]))
    run(*cpp)
    run(args.clang, "--driver-mode=g++", "client.o", "bridge.o", "-o", "cpp.exe")
    run(str(root / "cpp.exe"), expected=42)
    mismatch = run(*DCI_TOOL, "close-functions", "--requests", "mismatch.requests", *cpp[len(command):], expected=2)
    assert "static assertion failed" in mismatch.stderr, mismatch.stderr
    write("provider.hpp", header.replace("first, second", "second, first"))
    run(*cpp, expected=2)
    write("provider.hpp", header.replace("T twice(T x) { return x+x; }", "void twice(T) {}"))
    run(*cpp, expected=2)
    if args.rustc:
        write("provider.rs", """pub fn twice<T: Copy+std::ops::Add<Output=T>>(x:T)->T { x+x }
pub mod math {
#[repr(C)] #[derive(Copy,Clone)] pub struct Boxed<T> { pub value:T }
impl<T: Copy> Boxed<T> { pub fn copied(&self) -> T { self.value } }
#[repr(C)] #[derive(Copy, Clone)] pub struct Pair<T> { pub first:T, pub second:T, pub extra:i64, pub last:i64 }
impl<T: Copy+std::ops::Add<Output=T>> Pair<T> {
    pub fn sum(&self) -> T { self.first + self.second }
    pub fn set(&mut self, n:T) { self.second = n; }
    pub fn convert<U>(&self, value:U) -> U { value }
}
pub fn make<T>(first:T,second:T) -> Pair<T> { Pair {first,second,extra:0,last:0} }
pub fn same<T>(value:T) -> T {value}
}""")
        rust_target = next(s.removeprefix("host: ") for s in run(args.rustc, "-vV").stdout.splitlines()
                           if s.startswith("host: "))
        result = run(*command, "--lang", "rust", "--compiler", args.rustc, "--provider", "provider.rs",
                     "--target", rust_target, "-o", "bridge.a")
        libs = shlex.split(next(line.partition("native-static-libs: ")[2] for line in result.stderr.splitlines()
                                if "native-static-libs: " in line))
        if "msvc" in rust_target:
            libs = [arg for lib in libs for arg in ("-Xlinker", lib)]
        run(args.clang, "client.o", "bridge.a", *libs, "-o", "rust.exe")
        run(str(root / "rust.exe"), expected=42)

    contract_file.with_suffix(".saved").rename(contract_file)
    verify_portable(args, root, run, write, compiler, triple)


def verify_portable(args, root, run, write, compiler, triple):
    write("portable_api.vyx", '''module wire;
@[dcib_import("layouts.dcib")]
extern "dci" {
    public bridge.Cell<T> { pub value:T, pub fn copied(&self)->T; }
    @[dci_open("bridge.identity")] pub fn identity<T>(value:T)->T;
    @[dci_open("bridge.replace")] pub fn replace<T>(out:&mut T, value:T)->void;
    @[dci_open("bridge.cell")] pub fn cell<T>(value:T)->Cell<T>;
    @[dci_open("bridge.first")] pub fn first<T, Tail...>(value:T, rest:Tail...)->T;
    @[dci_open("bridge.arity")] pub fn arity<Ts...>(values:Ts...)->i32;
}
''')
    fields = '''module caller; use wire;
@[repr(C)] struct Header { private tag:u8, valid:bool, payload:i32 }
@[repr(C)] @[packed(2)] struct Packet { lead:i16, header:Header, words:[u16; 3] }
@[repr(C)] @[align(16)] struct Wide { words:[i32; 2], tail:isize }
fn main()->i32 {
    let header = Header { tag: 7, valid: true, payload: 27 };
    let packet = Packet { lead: -2, header: header, words: [3, 11, 5] };
    let copy = identity(packet);
    if (copy.lead != -2 || !copy.header.valid || copy.header.tag != 7 || copy.words[1] != 11) { return 1; }
    let wide = identity(Wide { words: [5, 7], tail: 9 });
    if (wide.words[0] + wide.tail as i32 != 14) { return 2; }
    var state = Header { tag: 0, valid: false, payload: 0 };
    replace(&mut state, cell(header).copied());
    if (state.payload != 27 || !state.valid || identity(254u8) != 254u8) { return 3; }
    PACKS
    return state.payload + copy.words[1] as i32 + 4;
}'''
    pack_calls = ("if (arity() != 0 || arity(state, 3u8, copy) != 3) { return 5; }\n"
                  "    if (first(copy, state, true).header.tag != 7) { return 6; }")
    write("portable.vyx", fields.replace("PACKS", pack_calls))
    write("portable.hpp", '''namespace bridge {
template<class T> T identity(T x) { return x; }
template<class T> void replace(T& out, T x) { out = x; }
template<class T> struct Cell { T value; T copied() const { return value; } };
template<class T> Cell<T> cell(T x) { return {x}; }
template<class T, class... Tail> T first(T x, Tail...) { return x; }
template<class... T> int arity(T...) { return sizeof...(T); }
}''')
    args_vyx = ["--module-source", "portable_api.vyx"]
    run(compiler, "portable.vyx", *args_vyx, "--emit=dci-requests", "-o", "portable.requests")
    run(compiler, "portable.vyx", *args_vyx, "--emit=obj", "-o", "portable.o")
    requests = (root / "portable.requests").read_text(encoding="utf8").splitlines()
    records = [line.split("\t") for line in requests if line.startswith("record\t")]
    assert len(records) == 3 and any("array:3:u16" in row[4] for row in records), requests
    arities = sorted(len(row.split("\t")[2].split(",")) if row.split("\t")[2] else 0
                     for row in requests if row.startswith("bridge.arity\t"))
    assert arities == [0, 3], requests
    cpp = ["--lang", "cpp", "--compiler", args.clang, "--provider", "portable.hpp",
           "--target", triple, "-o", "portable-provider.o"]
    run(*DCI_TOOL, "close-functions", "--requests", "portable.requests", *cpp)
    run(args.clang, "--driver-mode=g++", "portable.o", "portable-provider.o", "-o", "portable-cpp.exe")
    run(str(root / "portable-cpp.exe"), expected=42)
    wrong = list(records[0]); wrong[2] = str(int(wrong[2]) + 1)
    write("bad-layout.requests", "\n".join("\t".join(wrong) if row == "\t".join(records[0]) else row for row in requests))
    assert "static assertion failed" in run(*DCI_TOOL, "close-functions", "--requests", "bad-layout.requests", *cpp, expected=2).stderr
    write("unstable.vyx", "module caller; use wire; struct Bad { n: i32 } fn bad(x: Bad)->Bad { return identity(x); }")
    assert "repr(C)" in run(compiler, "unstable.vyx", *args_vyx, "--emit=obj", "-o", "bad.o", expected=1).stderr
    if not args.rustc:
        return
    write("portable.vyx", fields.replace("PACKS", ""))
    write("portable.rs", '''pub mod bridge {
pub fn identity<T>(x: T) -> T { x }
pub fn replace<T>(out: &mut T, x: T) { *out = x; }
#[repr(C)] #[derive(Copy, Clone)] pub struct Cell<T> { pub value: T }
impl<T: Copy> Cell<T> { pub fn copied(&self) -> T { self.value } }
pub fn cell<T>(value: T) -> Cell<T> { Cell { value } }
}''')
    run(compiler, "portable.vyx", *args_vyx, "--emit=dci-requests", "-o", "portable-rust.requests")
    run(compiler, "portable.vyx", *args_vyx, "--emit=obj", "-o", "portable.o")
    target = next(s.removeprefix("host: ") for s in run(args.rustc, "-vV").stdout.splitlines() if s.startswith("host: "))
    result = run(*DCI_TOOL, "close-functions", "--requests", "portable-rust.requests", "--lang", "rust",
                 "--compiler", args.rustc, "--provider", "portable.rs", "--target", target, "-o", "portable-provider.a")
    libs = shlex.split(next(line.partition("native-static-libs: ")[2] for line in result.stderr.splitlines() if "native-static-libs: " in line))
    if "msvc" in target:
        libs = [arg for lib in libs for arg in ("-Xlinker", lib)]
    run(args.clang, "portable.o", "portable-provider.a", *libs, "-o", "portable-rust.exe")
    run(str(root / "portable-rust.exe"), expected=42)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--clang", required=True)
    parser.add_argument("--rustc")
    with tempfile.TemporaryDirectory() as tmp:
        verify(parser.parse_args(), Path(tmp))
