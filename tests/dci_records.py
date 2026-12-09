"""Native callers, producers and separately compiled clients for DCI value records."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/dci"))
import dcib


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--clang", required=True)
    args = parser.parse_args()
    cc = args.compiler.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def write(name, source):
            (root / name).write_text(source, encoding="utf8")

        def run(*argv, result=0, error=None):
            cmd = subprocess.run(
                argv,
                cwd=root,
                env=dict(os.environ, VYX_PYTHON=sys.executable),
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
@[dci_export(symbol="adjust_pair")] pub fn adjust(p: Pair, n: i32) -> Pair {
    return Pair {x:p.x+n,y:p.y};
}
@[dci_export(symbol="with_point")] pub fn replace(b: Box, p: Pair) -> Box {
    return Box {tag:b.tag,point:p,total:b.total};
}
""",
        )
        types = "typedef struct Pair {int x,y;} Pair; typedef struct Box {long long tag; Pair point; double total;} Box;\n"
        write(
            "client.c",
            types
            + """extern Pair adjust_pair(Pair, int);
extern Box with_point(Box, Pair);
int main(void) {
    Pair p = adjust_pair((Pair){2,1},39);
    Box b = with_point((Box){12,{4,5},3.25}, p);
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
    return b.point.x + b.point.y;
}
""",
        )
        run(cc, "geometry.vyx", "--emit=dcib", "-o", "geometry.dcib")
        run(cc, "dci", "validate", "--strict", "geometry.dcib")
        run(cc, "geometry.vyx", "--emit=obj", "-o", "geometry.o")
        run(args.clang, "client.c", "geometry.o", "-o", "c-client.exe")
        run(root / "c-client.exe", result=42)

        def separated(contract, obj):
            run(
                cc,
                "dci",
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
            run(args.clang, "client.o", obj, "-o", "client.exe")
            run(root / "client.exe", result=42)

        separated("geometry.dcib", "geometry.o")

        write(
            "producer.hpp",
            types
            + """extern "C" Pair adjust(Pair, int) noexcept;
extern "C" Box replace(Box, Pair) noexcept;
""",
        )
        write(
            "producer.cpp",
            """#include "producer.hpp"
Pair adjust(Pair p, int n) noexcept {p.x+=n;return p;}
Box replace(Box b, Pair p) noexcept {b.point=p;return b;}
""",
        )
        run(args.clang, "-c", "producer.cpp", "-o", "producer.o")
        run(
            cc,
            "dci",
            "adapter",
            "--language",
            "cpp",
            "producer.hpp",
            "--toolchain",
            "clang",
            "--compiler",
            args.clang,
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
        run(cc, "api.vyx", result=1, error="DCI signature missing")
        write("api.vyx", original)
        doc = dcib.decode((root / "native.dcib").read_bytes())
        layout = next(l for l in doc["exports"]["layouts"] if l["type_name"] == "Pair")
        layout["fields"][0]["offset"] = 4
        (root / "native.dcib").write_bytes(dcib.encode(doc))
        run(cc, "api.vyx", result=1, error="layout")


if __name__ == "__main__":
    main()
