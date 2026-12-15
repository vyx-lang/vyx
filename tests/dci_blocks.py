"""Link native DCI block imports and run after moving the compilation contract."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DCI_TOOL = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "dci"))
import dcib


def verify(args, root):
    compiler = Path(args.compiler).resolve()
    env = dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-dci-tools")

    def run(*command, expected=0, error=None, environment=env):
        result = subprocess.run(command, cwd=root, env=environment, capture_output=True, text=True)
        assert result.returncode == expected, (command, result.returncode, result.stdout, result.stderr)
        if error:
            assert error in result.stderr, result.stderr
        return result

    def write(name, text):
        (root / name).write_text(text, encoding="utf-8")

    write("provider.vyx", """module native_api;
pub struct Counter { pub value: i32 }
export "dci" {
    @[dci_export("increment")]
    pub fn bump(item: Counter, step: i32) -> Counter { return Counter {value:item.value+step}; }
    pub fn answer() -> i32 { return 30; }
    @[dci_export("offset")]
    pub fn bias() -> i32;
}
fn bias() -> i32 { return 10; }
static_assert(answer() + bias() == 40);
""")
    (root / "contracts").mkdir()
    (root / "interfaces").mkdir()
    contract = root / "contracts" / "native.dcib"
    run(compiler, "provider.vyx", "--emit=dcib", "-o", contract)
    run(compiler, "provider.vyx", "--emit=obj", "-o", "provider.o")
    run(*DCI_TOOL, "validate", "--strict", contract)
    symbols = {item["name"]: item for item in dcib.decode(contract.read_bytes())["exports"]["symbols"]}
    assert set(symbols) == {"increment", "offset", "answer"}, symbols
    assert symbols["increment"]["link_name"] == "increment"
    assert symbols["offset"]["link_name"] == "offset"

    # On arm64 the four-byte Counter travels in an eight-byte argument
    # register, while its return carrier stays i32. Check this on every host.
    arm = root / "arm64.dcib"
    run(compiler, "provider.vyx", "--emit=dcib", "-o", arm,
        environment=dict(env, VYX_TARGET_TRIPLE="arm64-apple-darwin24",
                         VYX_TARGET_LAYOUT="64,8,1,2,4,8,4,8,0"))
    run(*DCI_TOOL, "validate", "--strict", arm)
    doc = dcib.decode(arm.read_bytes())
    abi = next(s["abi"] for s in doc["exports"]["symbols"] if s["name"] == "increment")
    item = abi["parameters"][0]
    assert item["size"] == 4 and item["coerce_to"]["name"] == "i64"
    assert abi["return"]["coerce_to"]["name"] == "i32"
    bad = root / "bad-width.dcib"
    for slot, wrong in ((abi["return"], "i64"), (item, "f64"), (item, "i16")):
        carrier = slot["coerce_to"]
        saved = carrier["name"]
        carrier["name"] = wrong
        bad.write_bytes(dcib.encode(doc))
        run(*DCI_TOOL, "validate", "--strict", bad, expected=1, error="target width")
        carrier["name"] = saved

    write("api.vyx", """module host_api;
@[dcib_import("contracts/native.dcib")]
extern "dci" {
    public Counter {
        pub value: i32,
        pub fn get(&self) -> i32;
    }
    @[dci_open("increment")] pub fn add(item: Counter, step: i32) -> Counter;
    pub fn answer() -> i32;
    @[dci_open] pub fn offset() -> i32;
}
""")
    write("client.vyx", """module app; use host_api;
fn main() -> i32 {
    let counter = add(Counter {value:answer()}, offset()+2);
    return counter.get();
}
""")
    interface = root / "interfaces" / "api.vyi"
    assert "dci contracts/native.dcib" in run(compiler, "api.vyx", "--emit=deps").stdout
    run(compiler, "api.vyx", "--emit=vyi", "-o", interface)
    assert '@[dcib_import("../contracts/native.dcib")]' in interface.read_text(encoding="utf-8")
    client = [compiler, "client.vyx", "--interface", interface]
    run(*client, "--emit=dci-requests", "-o", "calls.tsv")
    write("counter.hpp", "struct Counter { __INT32_TYPE__ value; __INT32_TYPE__ get() const { return value; } };")
    target = run(args.clang, "-dumpmachine").stdout.strip()
    run(*DCI_TOOL, "close-functions", "--requests", "calls.tsv",
        "--lang", "cpp", "--provider", "counter.hpp", "--compiler", args.clang, "--target", target, "-o", "methods.o")
    run(*client, "--emit=obj", "-o", "client.o")
    run(args.clang, "--driver-mode=g++", "provider.o", "client.o", "methods.o",
        compiler.parent / "vyx_runtime.a", "-o", "client.exe")

    prefix = '@[dcib_import("contracts/native.dcib")] extern "dci" { '
    write("wrong_record.vyx", prefix + 'public Counter; }')
    run(compiler, "wrong_record.vyx", expected=1, error="expected {")
    write("wrong_record.vyx", prefix + 'public Counter { pub value } }')
    run(compiler, "wrong_record.vyx", expected=1, error="expected :")
    write("wrong_record.vyx", prefix + 'public Counter { pub value: i64 } }')
    run(compiler, "wrong_record.vyx", expected=1, error="DCI record signature differs from the contract")
    write("wrong_export.vyx", 'export "dci" { pub fn missing(); }')
    run(compiler, "wrong_export.vyx", expected=1, error="no matching Vyx definition")

    contract.rename(contract.with_suffix(".saved"))
    run(root / "client.exe", expected=42, environment=dict(env, VYX_PYTHON=str(root / "missing-python")))
    run(compiler, "client.vyx", "--interface", interface, expected=1, error="native.dcib")

    # Keep distinct producer identities when Converter must disambiguate local names.
    write("qualified.vyx", """pub struct Left { pub value:i32 }
pub struct Right { pub value:i64 }
export "dci" {
    pub fn left(x:Left) -> i32 { return x.value; }
    pub fn right(x:Right) -> i64 { return x.value; }
}
""")
    measured = root / "qualified.dcib"
    run(compiler, "qualified.vyx", "--emit=dcib", "-o", measured)
    run(compiler, "qualified.vyx", "--emit=obj", "-o", "qualified.o")
    doc = dcib.decode(measured.read_bytes())
    doc["source"]["language"] = "rust"
    names = {"Left": "one::Pair", "Right": "two::Pair"}
    for layout in doc["exports"]["layouts"]:
        layout["type_name"] = names[layout["type_name"]]
    for symbol in doc["exports"]["symbols"]:
        param = symbol["params"][0]["type"]
        param["name"] = names[param["name"]]
    measured.write_bytes(dcib.encode(doc))
    run(*DCI_TOOL, "convert", measured, "--module", "qualified", "-o", "qualified_api.vyx")
    run(compiler, "qualified_api.vyx", "--emit=vyi", "-o", "qualified.vyi")
    write("qualified_user.vyx", """module client; use qualified;
fn main()->i32 { return left(Pair {value:40}) + (right(_dci_3_two_4_Pair {value:2}) as i32); }
""")
    run(compiler, "qualified_user.vyx", "--interface", "qualified.vyi", "--emit=obj", "-o", "qualified_user.o")
    run(args.clang, "qualified.o", "qualified_user.o", "-o", "qualified.exe")
    run(root / "qualified.exe", expected=42)

    # The same source spelling belongs to different contracts in these two
    # modules. Resolving one record must never select the other block's layout.
    for side, ty, value in (("first", "i32", 40), ("second", "i64", 2)):
        source = f"source_{side}.vyx"
        write(source, f"""module source_{side};
pub struct Counter {{ pub value: {ty} }}
export "dci" {{
    pub fn extract_{side}(item: Counter) -> {ty} {{ return item.value; }}
}}
""")
        run(compiler, source, "--emit=dcib", "-o", f"{side}.dcib")
        run(compiler, source, "--emit=obj", "-o", f"{side}.o")
        write(f"{side}.vyx", f"""module imported_{side};
@[dcib_import("{side}.dcib")]
extern "dci" {{
    public Counter {{ pub value: {ty} }}
    pub fn extract_{side}(item: Counter) -> {ty};
}}
pub fn value_{side}() -> i32 {{ return extract_{side}(Counter {{value: {value}}}) as i32; }}
""")
    for a, b in (("first", "second"), ("second", "first")):
        write("both.vyx", f"""module both; use imported_{a}; use imported_{b};
fn main() -> i32 {{ return value_{a}() + value_{b}(); }}
""")
        run(compiler, "both.vyx", "--module-source", f"{a}.vyx", "--module-source", f"{b}.vyx",
            "--emit=obj", "-o", "both.o")
        run(args.clang, "both.o", "first.o", "second.o", "-o", "both.exe")
        run(root / "both.exe", expected=42)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--clang", required=True)
    with tempfile.TemporaryDirectory() as tmp:
        verify(parser.parse_args(), Path(tmp))
