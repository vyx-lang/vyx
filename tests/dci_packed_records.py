"""Check packed and over-aligned DCI records on both sides of a native boundary."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DCI_TOOL = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/dci"))
import dcib


def verify(compiler, clang, work):
    def run(*command, status=0, diagnostic=None):
        p = subprocess.run(command, cwd=work, env=dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-dci-tools"),
                           capture_output=True, text=True)
        assert p.returncode == status, (command, p.returncode, p.stderr)
        if diagnostic:
            assert diagnostic in p.stderr, p.stderr
        return p.stdout

    def write(name, data):
        (work / name).write_text(data, encoding="utf8")

    header = """#pragma pack(push, 2)
struct Packet { unsigned char tag; int count; };
#pragma pack(pop)
struct alignas(32) Envelope { unsigned char tag; Packet data; };
extern "C" Packet change(Packet p) noexcept;
extern "C" Envelope relay(Envelope e) noexcept;
"""
    write("producer.hpp", header)
    write("producer.cpp", '''#include "producer.hpp"
Packet change(Packet p) noexcept { p.count += p.tag; return p; }
Envelope relay(Envelope e) noexcept { e.data = change(e.data); return e; }
''')
    write("caller.cpp", '''#include "producer.hpp"
int main() { Envelope e{5, {2, 38}}; return change(relay(e).data).count; }
''')
    write("impl.vyx", '''module impl_api;
@[packed(2)] pub struct Packet { pub tag: u8, pub count: i32 }
@[align(32)] pub struct Envelope { pub tag: u8, pub data: Packet }
@[dci_export(symbol="change")] pub fn change(p:Packet)->Packet {
    return Packet { tag:p.tag, count:p.count+(p.tag as i32) };
}
@[dci_export(symbol="relay")] pub fn relay(e:Envelope)->Envelope {
    return Envelope { tag:e.tag, data:change(e.data) };
}
''')
    write("caller.vyx", '''module client; use imported;
fn main()->i32 {
    let e = Envelope { tag:5, data:Packet { tag:2, count:38 } };
    return change(relay(e).data).count;
}
''')
    run(compiler, "impl.vyx", "--emit=obj", "-o", "impl.o")
    run(compiler, "impl.vyx", "--emit=dcib", "-o", "vyx.dcib")
    run(clang, "caller.cpp", "impl.o", "-o", "c.exe")
    run(work / "c.exe", status=42)
    run(clang, "-c", "producer.cpp", "-o", "producer.o")
    target = run(clang, "-dumpmachine").strip()
    run(*DCI_TOOL, "adapter", "--language", "cpp", "producer.hpp", "--toolchain", "clang",
        "--target", target, "--compiler", clang, "--extractor", clang, "-o", "cpp.dcib")
    for contract in ("vyx.dcib", "cpp.dcib"):
        run(*DCI_TOOL, "convert", contract, "--module", "imported", "-o", "api.vyx", "--force")
        run(compiler, "api.vyx", "--emit=vyi", "-o", "api.vyi")
        run(compiler, "caller.vyx", "--interface", "api.vyi", "--emit=obj", "-o", "caller.o")
        run(clang, "caller.o", "producer.o", "-o", "v.exe")
        run(work / "v.exe", status=42)
        if target.startswith("x86_64") and "linux" in target:
            run(compiler, "caller.vyx", "--interface", "api.vyi", "--emit=llvm", "-o", "caller.ll")
            calls = (work / "caller.ll").read_text().splitlines()
            for name, result_align, argument_align in [("change", 2, 8), ("relay", 32, 32)]:
                call = next(line for line in calls if "call void @" + name + "(" in line)
                assert "ptr sret(" in call and f") align {result_align} %" in call, call
                assert "ptr byval(" in call and f") align {argument_align} %" in call, call
        api = (work / "api.vyx").read_text()
        write("api.vyx", api.replace("@[packed(2)]", "@[packed(1)]"))
        run(compiler, "api.vyx", status=1, diagnostic="DCI record signature differs from the contract")
    doc = dcib.decode((work / "vyx.dcib").read_bytes())
    packet = next(layout for layout in doc["exports"]["layouts"] if layout["type_name"] == "Packet")
    assert (packet["size"], packet["alignment"], packet["fields"][1]["offset"]) == (6, 2, 2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--clang", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        verify(args.compiler.resolve(), args.clang, Path(tmp))
