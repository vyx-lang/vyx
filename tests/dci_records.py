"""Native callers, producers and separately compiled clients for DCI value records."""

import argparse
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


if __name__ == "__main__":
    main()
