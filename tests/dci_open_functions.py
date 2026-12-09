"""Resolve Vyx open calls from a published interface and link each producer."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


def verify(args, root):
    env = dict(os.environ, VYX_PYTHON=sys.executable)

    def run(*command, expected=0):
        result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
        assert result.returncode == expected, (command, result.returncode, result.stdout, result.stderr)
        return result

    def write(name, contents):
        (root / name).write_text(contents, encoding="utf8")

    compiler = str(Path(args.compiler).resolve())
    write("provider.vyx", 'module interface_api; @[dci_open("math.twice")] pub fn twice<T>(x:T)->T;')
    write("client.vyx", """module client; use interface_api;
fn relay<T>(x:T)->T { return twice(x); }
fn main()->i32 {
    if (twice::<i64>(3) != 6) { return 1; }
    return relay::<i32>(10) + twice::<i32>(11);
}""")
    run(compiler, "provider.vyx", "--emit=vyi", "-o", "module.vyi")
    client = [compiler, "client.vyx", "--interface", "module.vyi"]
    run(*client, "--emit=dci-requests", "-o", "requests")
    rows = (root / "requests").read_text().splitlines()
    assert len(rows) == 2 and {row.split("\t")[2] for row in rows} == {"i32", "i64"}, rows
    run(*client, "--emit=obj", "-o", "client.o")
    command = [compiler, "dci", "close-functions", "--requests", "requests", "--requests", "requests"]
    triple = run(args.clang, "-dumpmachine").stdout.strip()
    write("provider.hpp", "namespace math { template<class T> T twice(T x) { return x+x; } }")
    cpp = [*command, "--lang", "cpp", "--compiler", args.clang, "--provider", "provider.hpp",
           "--target", triple, "-o", "bridge.o"]
    run(*cpp)
    run(args.clang, "--driver-mode=g++", "client.o", "bridge.o", "-o", "cpp.exe")
    run(str(root / "cpp.exe"), expected=42)
    write("provider.hpp", "namespace math { template<class T> void twice(T) {} }")
    run(*cpp, expected=1)
    if args.rustc:
        write("provider.rs", "pub mod math { pub fn twice<T: Copy+std::ops::Add<Output=T>>(x:T)->T {x+x} }")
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--clang", required=True)
    parser.add_argument("--rustc")
    with tempfile.TemporaryDirectory() as tmp:
        verify(parser.parse_args(), Path(tmp))
