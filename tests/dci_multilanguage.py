"""Link C++, Rust and Zig providers measured independently into a Vyx caller."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    for name in ("compiler", "clang", "rustc", "zig"):
        parser.add_argument("--" + name, required=True)
    tools = parser.parse_args()
    vyxc = str(Path(tools.compiler).resolve())
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)

        def run(*args):
            return subprocess.run(args, cwd=root, check=True, capture_output=True, text=True)

        def write(name, source):
            (root / name).write_text(source, encoding="utf-8")

        triple = run(tools.clang, "-dumpmachine").stdout.strip()
        rust_target = next(line.split(": ")[1] for line in run(tools.rustc, "-vV").stdout.splitlines()
                           if line.startswith("host: "))
        arch, *parts = rust_target.split("-")
        zig_target = "-".join([arch, *[p for p in parts if p not in {"unknown", "pc", "apple"}]])
        if "darwin" in zig_target:
            zig_target = arch + "-macos"
        write("add.hpp", 'extern "C" int cpp_add(int x, int y) noexcept;')
        write("add.cpp", '#include "add.hpp"\nint cpp_add(int x,int y) noexcept { return x+y; }')
        write("check.rs", '#[no_mangle] pub extern "C" fn rust_double(x:i32)->i32 {x.wrapping_mul(2)}')
        write("pair.zig", "pub const Pair = extern struct { a: i32, b: i32 };\n"
              "export fn zig_sum(p: Pair) i32 { return p.a +% p.b; }")
        try:
            run(vyxc, "dci", "adapter", "--language", "cpp", "add.hpp", "--toolchain", "clang",
                "--compiler", tools.clang, "--target", triple, "--extractor", tools.clang, "-o", "cpp.dcib")
            run(vyxc, "dci", "adapter", "--language", "rust", "check.rs", "--compiler", tools.rustc,
                "--target", rust_target, "--namespace", "check", "-o", "rust.dcib")
            run(vyxc, "dci", "adapter", "--language", "zig", "pair.zig", "--compiler", tools.zig,
                "--target", zig_target, "--namespace", "pair", "-o", "zig.dcib")
            modules = []
            for provider in ("cpp", "rust", "zig"):
                run(vyxc, "dci", "validate", "--strict", provider + ".dcib")
                run(vyxc, "dci", "convert", provider + ".dcib", "--module", provider + "_api", "-o", provider + ".vyx")
                modules.extend(["--module-source", provider + ".vyx"])
            write("main.vyx", """module client; use cpp_api; use rust_api; use zig_api;
fn main() -> i32 {
    let pair = Pair { a: 7, b: 12 };
    return cpp_add(rust_double(zig_sum(pair)), 4);
}""")
            run(vyxc, "main.vyx", *modules, "--emit=obj", "-o", "main.o")
            run(tools.clang, "-c", "add.cpp", "-o", "cpp.o")
            run(tools.rustc, "--crate-type=lib", "-Cpanic=abort", "-Copt-level=2", "--emit=obj", "check.rs", "-o", "rust.o")
            run(tools.zig, "build-obj", "-O", "ReleaseFast", "-target", zig_target, "pair.zig", "-femit-bin=zig.o")
            run(tools.clang, "main.o", "cpp.o", "rust.o", "zig.o", "-o", "client.exe")
        except subprocess.CalledProcessError as error:
            raise RuntimeError(f"{error.cmd}: {error.stdout}{error.stderr}") from error
        result = subprocess.run([root / "client.exe"], cwd=root)
        assert result.returncode == 42, result.returncode


if __name__ == "__main__":
    main()
