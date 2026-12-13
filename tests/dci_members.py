"""Link an independently compiled C++ implementation directly into a Vyx client."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

TOOL = (sys.executable, Path(__file__).resolve().parents[1] / "tools/dci/dci.py")
sys.path.insert(0, str(TOOL[1].parent))
import dcib


HEADER = """#pragma once
#include <memory>
#include <vector>
namespace test {
struct Source {
    static std::shared_ptr<Source> Create(int n);
    static int Drops();
    virtual std::vector<int> Read(int add) const = 0;
    virtual ~Source();
};
}
"""
IMPLEMENTATION = """#include "source.hpp"
#include <stdexcept>
namespace test {
static int drops;
struct Counter final : Source {
    explicit Counter(int n) : n(n) {}
    std::vector<int> Read(int add) const override {
        if (add < 0) throw std::runtime_error("negative");
        return {n + add};
    }
    int n;
};
std::shared_ptr<Source> Source::Create(int n) {
    if (!n) return {};
    return std::make_shared<Counter>(n);
}
Source::~Source() { ++drops; }
int Source::Drops() { return drops; }
}
"""
SPEC = """
[shared]
Source = "test::Source"
[values]
Numbers = "std::vector<int>"
[members]
"Source::Create(n:i32) -> Source" = ""
"Source::Drops() -> i32" = ""
"Source.Read(add:i32) -> Numbers" = ""
"Numbers.at(index:u64) -> i32" = ""
"""
CLIENT = """module client;
use test.native;
fn alias() -> Result<Source,i32> {
    let original = Source::Create(39)?;
    let other = original.clone()?;
    return Ok(other);
}
fn read() -> Result<i32,i32> {
    let handle = alias()?;
    let moved = handle;
    if (Source::Drops()? != 0) { return Err(10); }
    let numbers = moved.Read(3)?;
    return numbers.at(0);
}
fn fail_early() -> Result<Numbers,i32> {
    let obj = Source::Create(1)?;
    return obj.Read(-1);
}
fn run() -> Result<i32,i32> {
    let value = read()?;
    if (Source::Drops()? != 1) { return Err(11); }
    let thrown = match fail_early() { case Ok(v) => 0, case Err(e) => e };
    if (thrown != -3 || Source::Drops()? != 2) { return Err(12); }
    let empty = match Source::Create(0) { case Ok(v) => 0, case Err(e) => e };
    if (empty != -4 || Source::Drops()? != 2) { return Err(13); }
    return Ok(value);
}
fn main() -> i32 { return match run() { case Ok(n) => n, case Err(e) => e }; }
"""


def verify(root, compiler, clang):
    def run(*args, expected=0):
        result = subprocess.run(args, cwd=root, capture_output=True, text=True,
                                env=dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-tools"))
        if result.returncode != expected:
            raise AssertionError((args, result.returncode, result.stdout, result.stderr))
        return result

    triple = run(clang, "-dumpmachine").stdout.strip()
    if not triple.startswith("x86_64-") or not ("windows-msvc" in triple or "linux" in triple):
        print(f"No native member profile for {triple}")
        return
    (root / "source.hpp").write_text(HEADER)
    (root / "source.cpp").write_text(IMPLEMENTATION)
    (root / "api.toml").write_text(SPEC)
    (root / "client.vyx").write_text(CLIENT)
    flags = ["-fms-runtime-lib=dll"] if "windows" in triple else []
    run(clang, "--driver-mode=g++", "-std=c++20", *flags, "-c", "source.cpp", "-o", "source.o")
    run(*TOOL, "adapter", "--language", "cpp", "source.hpp", "--compiler", clang,
        "--target", triple, "--std", "c++20", "--member-api", "api.toml",
        "--member-feature", "read=on", "--member-feature", "optional=off", "-o", "test.dcib")
    run(*TOOL, "validate", "--strict", "test.dcib")
    run(*TOOL, "convert", "test.dcib", "--deny-rejected", "--module", "test.native", "-o", "native.vyx")
    imports = (root / "native.vyx").read_text()
    method = "pub fn Read(&self, add: i32) -> Result<Numbers,i32>;"
    assert method in imports
    imports = imports.replace(method, f'@[dci_feature("read")] {{ {method} }}\n'
                              '@[dci_feature("optional")] { pub fn Missing(&self) -> Result<i32,i32>; }')
    (root / "native.vyx").write_text(imports)
    run(compiler, "native.vyx", "--emit=vyi", "-o", "native.vyi")
    published = (root / "native.vyi").read_text()
    assert method in published and "Missing" not in published and "dci_feature" not in published
    for wrong, reason in (
        (imports.replace('"read"', '"typo"'), "unknown DCI feature"),
        (imports.replace('"optional"', '"read"'), "DCI member signature"),
        (imports.replace("fn drop(&mut self) -> void;", ""), "missing its contract destructor"),
        (imports.replace("Read(&self", "Read(&mut self"), "DCI member signature"),
        (imports.replace("Result<Numbers,i32>", "Result<Source,i32>"), "DCI member signature"),
        (imports.replace("public Numbers {", '}\n@[dcib_import("test.dcib")]\nextern "dci" {\npublic Numbers {'),
         "DCI member signature"),
        (imports + "fn fake()->Source { return Source { _native: null }; }", "storage is opaque"),
        (imports + "fn bad(a:Source)->Result<Numbers,i32> { let b=a; return a.Read(2); }", "moved"),
    ):
        (root / "invalid.vyx").write_text(wrong)
        diagnostic = run(compiler, "invalid.vyx", "--emit=mir", expected=1).stderr
        assert reason in diagnostic, diagnostic

    client = (compiler, "client.vyx", "--module-source", "native.vyx")
    contract = root / "test.dcib"
    original = contract.read_bytes()
    for change, producer_error, consumer_error in (
        (lambda c: c["lifecycle"].update(destroy="wrong"), "matching destructor", "destructor mismatch"),
        (lambda c: c["members"][0]["return"].update(ownership="copy"),
         "invalid class ownership", "DCI member signature"),
        (lambda c: c.update(alignment=3), "inconsistent native layout", "invalid DCI native class"),
    ):
        changed = dcib.decode(original)
        change(changed["exports"]["classes"][0])
        contract.write_bytes(dcib.encode(changed))
        assert producer_error in run(*TOOL, "validate", "--strict", "test.dcib", expected=1).stderr
        assert consumer_error in run(*client, "--emit=mir", expected=1).stderr
    contract.write_bytes(original)

    run(*client, "--emit=llvm", "-O0", "-o", "debug.ll")
    ir = (root / "debug.ll").read_text()
    assert "@__dci_expr_" not in ir and "Create" in ir and "Drops" in ir
    for level in ("-O0", "-O2"):
        run(*client, "--emit=exe", level, "--link-obj", "source.o", "-o", level[1:] + ".exe")
    (root / "dci-test.bc").write_bytes(b"BC broken")
    assert "artifact differs" in run(*client, "--emit=mir", expected=1).stderr
    for artifact in ("test.dcib", "dci-test.bc", "native.vyx", "source.hpp", "source.o"):
        (root / artifact).unlink()
    for name in ("O0.exe", "O2.exe"):
        run(root / name, expected=42)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--clang", required=True)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-dci-members-") as directory:
        verify(Path(directory), Path(options.compiler).resolve(), options.clang)
