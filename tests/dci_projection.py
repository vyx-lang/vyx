"""Exercise the C++ producer with a real virtual dispatch and no GPU dependency."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = (sys.executable, Path(__file__).resolve().parents[1] / "tools/dci/dci.py")
HEADER = """#pragma once
#include <memory>
#include <vector>
#include <stdexcept>
namespace demo {
inline int destroyed;
struct Options { int seed = 0; };
struct Base {
    virtual ~Base() { ++destroyed; }
    virtual std::vector<int> items(int add) const = 0;
};
struct Sample final : Base {
    int number;
    Sample(int n) : number(n) {}
    std::vector<int> items(int add) const override {
        if (add < 0) throw std::runtime_error("negative");
        return {number + add};
    }
};
inline std::shared_ptr<Base> open(Options config) {
    if (!config.seed) return {};
    return std::make_shared<Sample>(config.seed);
}
}
"""
SPEC = """
[values]
Numbers = "std::vector<int>"
OptionsAlias = "demo::Options"

[calls.create]
args = ["seed:i32"]
init = { opts = "OptionsAlias" }
fields = { "opts.seed" = "seed" }
before = ["adjust(opts.seed)"]
call = "demo::open(opts)"
result = "Base"

[calls.share]
args = ["base:Base?"]
call = "base"
result = "Base"

[calls.items]
args = ["base:Base", "add:i32"]
call = "base->items(add)"
result = "Numbers"

[calls.first]
args = ["list:Numbers"]
call = "list.at(0)"
result = "i32"

[calls.drops]
call = "demo::destroyed"
result = "i32"
"""
CLIENT = """module client;
use binding;
fn main() -> i32 {
    var obj: rawptr = null;
    var alias: rawptr = null;
    var values: rawptr = null;
    var n = 0;
    if (create(0,ptr_from_ref(&mut obj)) != -4 || obj != null) { return 1; }
    if (share(null,ptr_from_ref(&mut alias)) != -4) { return 2; }
    if (items(null,1,ptr_from_ref(&mut values)) != -2) { return 3; }
    if (create(39,ptr_from_ref(&mut obj)) != 0) { return 4; }
    if (share(obj,ptr_from_ref(&mut alias)) != 0) { return 5; }
    release_Base(obj);
    if (drops(ptr_from_ref(&mut n)) != 0 || n != 0) { return 6; }
    if (items(alias,-1,ptr_from_ref(&mut values)) != -3 || values != null) { return 7; }
    if (*last_dci_error() != 110u8) { return 8; }
    if (items(alias,2,ptr_from_ref(&mut values)) != 0) { return 9; }
    release_Base(alias);
    if (drops(ptr_from_ref(&mut n)) != 0 || n != 1) { return 10; }
    if (first(values,ptr_from_ref(&mut n)) != 0) { return 11; }
    release_Numbers(values);
    return n;
}
"""


def verify(root, compiler, clang):
    def run(*args, expected=0):
        result = subprocess.run(args, cwd=root, capture_output=True, text=True,
                                env=dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-tools"))
        if result.returncode != expected:
            raise AssertionError((args, result.returncode, result.stdout, result.stderr))
        return result

    triple = run(clang, "-dumpmachine").stdout.strip()
    (root / "demo.hpp").write_text(HEADER)
    (root / "helper.hpp").write_text("inline void adjust(int& seed) { if (seed) ++seed; }\n")
    (root / "client.vyx").write_text(CLIENT)
    spec = root / "demo.toml"
    project = (*TOOL, "project-cpp", "--header", "demo.hpp", "--header", "helper.hpp", "--namespace", "demo",
               "--prefix", "demo_instances", "--output-dir", ".", spec)
    for original, typo, diagnostic in (
        ('"seed:i32"', '"seed:i32", "seed:i32"', "duplicate argument"),
        ('"seed:i32"', '"opts:i32"', "duplicate local"),
        ('init = { opts = "OptionsAlias" }', 'init = 0', "expected a TOML table"),
        ('["adjust(opts.seed)"]', '42', "expected an array"),
        ("opts.seed", "missing.seed", "no local descriptor"),
        ("base:Base?", "base:Numbers?", "only shared objects can be optional"),
    ):
        spec.write_text(SPEC.replace(original, typo))
        assert diagnostic in run(*project, expected=2).stderr
    spec.write_text(SPEC)
    run(*project)
    assert 'extern "C"' not in (root / "instances.cpp").read_text()
    run(clang, "--driver-mode=g++", "-std=c++20", "-I.", "-c", "instances.cpp", "-o", "instances.o")
    run(*TOOL, "adapter", "--language", "cpp", "api.hpp", "--toolchain", "clang",
        "--compiler", clang, "--extractor", clang, "--target", triple, "--std", "c++20",
        "--artifact", "instances.o", "-o", "demo.dcib")
    run(*TOOL, "validate", "--strict", "demo.dcib")
    run(*TOOL, "convert", "demo.dcib", "--deny-rejected", "--module", "binding", "-o", "binding.vyx")
    run(compiler, "binding.vyx", "--emit=vyi", "-o", "binding.vyi")
    run(compiler, "binding.vyx", "--emit=obj", "-o", "binding.o")
    run(compiler, "client.vyx", "--interface", "binding.vyi", "--emit=obj", "-o", "client.o")
    run(clang, "--driver-mode=g++", "instances.o", "binding.o", "client.o", "-o", "run.exe")
    (root / "demo.dcib").unlink()
    run(str(root / "run.exe"), expected=42)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--clang", required=True)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-dci-projection-") as directory:
        verify(Path(directory), Path(options.compiler).resolve(), options.clang)
