"""Native callers, producers and separately compiled clients for DCI value records."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DCI_TOOL = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/dci"))
import dcib


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--clang", required=True)
    args = parser.parse_args()
    triple = subprocess.check_output([args.clang, "-dumpmachine"], text=True).strip()
    cc = args.compiler.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def write(name, source):
            (root / name).write_text(source, encoding="utf8")

        def run(*argv, result=0, error=None):
            cmd = subprocess.run(
                argv,
                cwd=root,
                env=dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-dci-tools"),
                text=True,
                capture_output=True,
            )
            assert cmd.returncode == result, (argv, cmd.returncode, cmd.stderr)
            if error:
                assert error in cmd.stderr, cmd.stderr

        write(
            "geometry.vyx",
            """module Geometry;
pub struct Pair {pub x: i32, pub y: i32}
pub struct Box {pub tag: i64, pub point: Pair, pub total: f64}
pub struct Wide {pub a:i64,pub b:i64}
pub struct VectorPack {pub x:f32,pub y:f32,pub z:i64}
@[dci_export(symbol="adjust_pair")] pub fn adjust(p: Pair, n: i32) -> Pair {
    return Pair {x:p.x+n,y:p.y};
}
@[dci_export(symbol="with_point")] pub fn replace(b: Box, p: Pair) -> Box {
    return Box {tag:b.tag,point:p,total:b.total};
}
@[dci_export(symbol="record_pressure")] pub fn pressure(a:i64,b:i64,c:i64,d:i64,e:i64,w:Wide) -> i64 {
    return a+b+c+d+e+w.a+w.b;
}
@[dci_export(symbol="record_pack")] pub fn pack(p:VectorPack) -> VectorPack { return p; }
@[dci_export(symbol="record_sink")] pub fn sink(p:Pair, out:*i32) -> void { *out = p.x; }
""",
        )
        types = ("typedef struct Pair {int x,y;} Pair; typedef struct Box {long long tag; Pair point; double total;} Box;\n"
                 "typedef struct Wide {long long a,b;} Wide; typedef struct VectorPack {float x,y; long long z;} VectorPack;\n")
        write(
            "client.c",
            types
            + """extern Pair adjust_pair(Pair, int);
extern Box with_point(Box, Pair);
extern long long record_pressure(long long,long long,long long,long long,long long,Wide);
extern VectorPack record_pack(VectorPack);
extern void record_sink(Pair,int*);
int main(void) {
    Pair p = adjust_pair((Pair){2,1},39);
    Box b = with_point((Box){12,{4,5},3.25}, p);
    int out = 0; record_sink(p,&out);
    VectorPack v = record_pack((VectorPack){1.5f,2.5f,9});
    if (out!=41 || v.x!=1.5f || v.y!=2.5f || v.z!=9) return 2;
    if (record_pressure(1,2,3,4,5,(Wide){7,20})!=42) return 3;
    return b.tag == 12 && b.total == 3.25 ? b.point.x + b.point.y : 1;
}
""",
        )
        write(
            "client.vyx",
            """module Client; use foreign;
fn main() -> i32 {
    let p = adjust(Pair {x:2,y:1},39);
    let b = replace(Box {tag:12,point:Pair {x:4,y:5},total:3.25},p);
    if (b.tag != 12 || b.total != 3.25) { return 1; }
    let v = pack(VectorPack {x:1.5,y:2.5,z:9});
    if (v.x!=1.5 || v.y!=2.5 || v.z!=9) { return 2; }
    if (pressure(1,2,3,4,5,Wide {a:7,b:20})!=42) { return 3; }
    let out = new::<i32>(0); sink(p,out); let n = *out; delete(out); if (n!=41) { return 4; }
    return b.point.x + b.point.y;
}
""",
        )
        run(cc, "geometry.vyx", "--emit=dcib", "-o", "geometry.dcib")
        run(*DCI_TOOL, "validate", "--strict", "geometry.dcib")
        run(cc, "geometry.vyx", "--emit=obj", "-o", "geometry.o")
        run(args.clang, "client.c", "geometry.o", "-o", "c-client.exe")
        run(root / "c-client.exe", result=42)

        def separated(contract, obj):
            run(
                *DCI_TOOL,
                "convert",
                contract,
                "--module",
                "foreign",
                "-o",
                "api.vyx",
                "--force",
            )
            run(cc, "api.vyx", "--emit=vyi", "-o", "api.vyi")
            run(
                cc,
                "client.vyx",
                "--interface",
                "api.vyi",
                "--emit=obj",
                "-o",
                "client.o",
            )
            runtime = cc.parent / "vyx_runtime.a"
            run(args.clang, "client.o", obj, runtime, "-o", "client.exe")
            run(root / "client.exe", result=42)

        separated("geometry.dcib", "geometry.o")

        write(
            "producer.hpp",
            types
            + """extern "C" Pair adjust(Pair, int) noexcept;
extern "C" Box replace(Box, Pair) noexcept;
extern "C" long long pressure(long long,long long,long long,long long,long long,Wide) noexcept;
extern "C" VectorPack pack(VectorPack) noexcept;
extern "C" void sink(Pair,int*) noexcept;
/* dci-ownership
{"sink(Pair,int*)":{"parameters":{"1":"borrow_mut"}}}
dci-ownership-end */
""",
        )
        write(
            "producer.cpp",
            """#include "producer.hpp"
Pair adjust(Pair p, int n) noexcept {p.x+=n;return p;}
Box replace(Box b, Pair p) noexcept {b.point=p;return b;}
long long pressure(long long a,long long b,long long c,long long d,long long e,Wide w) noexcept { return a+b+c+d+e+w.a+w.b; }
VectorPack pack(VectorPack p) noexcept {return p;}
void sink(Pair p,int* out) noexcept {*out=p.x;}
""",
        )
        run(args.clang, "-c", "producer.cpp", "-o", "producer.o")
        run(
            *DCI_TOOL,
            "adapter",
            "--language",
            "cpp",
            "producer.hpp",
            "--toolchain",
            "clang",
            "--compiler",
            args.clang,
            "--target", triple,
            "--extractor",
            args.clang,
            "-o",
            "native.dcib",
        )
        separated("native.dcib", "producer.o")
        valid = (root / "geometry.vyx").read_text(encoding="utf8")
        write("geometry.vyx", valid.replace("pub x: i32", "x: i32"))
        run(cc, "geometry.vyx", "--emit=dcib", "-o", "bad.dcib", result=1, error="requires public fields")
        write("geometry.vyx", valid + "impl Pair {fn drop(&mut self) -> void {}}")
        run(cc, "geometry.vyx", "--emit=dcib", "-o", "bad.dcib", result=1, error="requires trivial destruction")
        original = (root / "api.vyx").read_text()
        write(
            "api.vyx",
            original.replace("pub x: i32, pub y: i32", "pub y: i32, pub x: i32"),
        )
        run(cc, "api.vyx", result=1, error="DCI record signature differs from the contract")
        write("api.vyx", original)
        doc = dcib.decode((root / "native.dcib").read_bytes())
        layout = next(l for l in doc["exports"]["layouts"] if l["type_name"] == "Pair")
        layout["fields"][0]["offset"] = 4
        (root / "native.dcib").write_bytes(dcib.encode(doc))
        run(cc, "api.vyx", result=1, error="layout")

        # Public namespace selection and overload deduction from unmodified
        # headers. Put the count FIRST to check that no fmt layout is assumed.
        write("views.hpp", """
#include <stddef.h>
namespace api {
template<class C> struct basic_string_view { size_t count; const C* bytes; };
template<class T> int length(const T& v) { return int(v.count) + (v.bytes[1] == 0 ? 39 : 0); }
template<class T> int length(int, const T&) { return 0; }
bool ready(int value);
}
namespace unrelated { bool ready(int value); }
""")
        write("views.cpp", '#include "views.hpp"\nbool api::ready(int n) { return n == 42; }\n')
        adapter = [*DCI_TOOL, "adapter", "--language", "cpp", "views.hpp",
                   "--compiler", args.clang, "--extractor", args.clang, "--target", triple,
                   "--compile-flags=-fno-exceptions", "--export-function", "api::*",
                   "--export-function", "api::length(api::basic_string_view<char>)",
                   "--instantiate-out", "selected.cpp", "-o", "views.dcib"]
        run(*adapter, "--implementation", "views.cpp")
        run(*DCI_TOOL, "convert", "views.dcib", "--module", "views", "-o", "views.vyx")
        source = (root / "views.vyx").read_text()
        assert "arg0: &str" in source and ":np;" in source, source
        doc = dcib.decode((root / "views.dcib").read_bytes())
        symbols = doc["exports"]["symbols"]
        assert sorted(s["name"] for s in symbols) == ["length", "ready"]
        assert not any("unrelated" in s["link_name"] for s in symbols)
        write("use_views.vyx", r'''module client;
use views;
fn main() -> i32 { if (ready(length("a\0b"))) { return 42; } return 1; }''')
        run(args.clang, "-std=c++17", "-fno-exceptions", "-c", "views.cpp", "-o", "views.o")
        run(args.clang, "-std=c++17", "-fno-exceptions", "-c", "selected.cpp", "-o", "instances.o")
        run(cc, "use_views.vyx", "--module-source", "views.vyx", "--emit=obj", "-o", "client.o")
        run(args.clang, "client.o", "views.o", "instances.o", cc.parent / "vyx_runtime.a", "-o", "views.exe")
        run(root / "views.exe", result=42)
        # Pinned declarations can select a unique free function without knowing
        # its mangled name. An explicit link must still match exactly.
        length = next(s for s in symbols if s["name"] == "length")
        selector = f'@[dci_native({json.dumps(length["link_name"])}, '
        assert selector in source
        alias = '@[dci_open("length")]\n    '
        write("views.vyx", source.replace(selector, alias + '@[dci_native("absent", '))
        run(cc, "views.vyx", result=1, error="DCI native value symbol missing from contract")
        portable = source.replace(selector, alias + "@[dci_native(")
        write("views.vyx", portable.replace(alias, '@[dci_open("absent")] '))
        run(cc, "views.vyx", result=1, error="DCI native value symbol missing from contract")
        write("views.vyx", portable)
        run(cc, "use_views.vyx", "--module-source", "views.vyx", "--emit=obj", "-o", "portable.o")
        run(args.clang, "portable.o", "views.o", "instances.o", cc.parent / "vyx_runtime.a", "-o", "portable.exe")
        run(root / "portable.exe", result=42)
        symbols.append(dict(length, link_name="other_length"))
        (root / "views.dcib").write_bytes(dcib.encode(doc))
        run(cc, "views.vyx", result=1, error="ambiguous DCI native value symbol")
        symbols.pop()
        layout = next(record for record in doc["exports"]["layouts"] if record.get("parameter_view"))
        layout["parameter_view"] = False
        (root / "views.dcib").write_bytes(dcib.encode(doc))
        run(cc, "views.vyx", result=1, error="invalid DCI borrowed view layout")
        layout["parameter_view"] = True
        param = next(s for s in symbols if s["name"] == "length")["params"][0]
        param["ownership"] = "borrow_mut"
        (root / "views.dcib").write_bytes(dcib.encode(doc))
        run(cc, "views.vyx", result=1, error="unsupported DCI native scalar parameter")
        write("missing.cpp", '#include "views.hpp"\n')
        run(*adapter, "--implementation", "missing.cpp", result=2, error="missing producer definition")


if __name__ == "__main__":
    main()
