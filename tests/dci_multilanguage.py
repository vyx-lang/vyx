"""Link C++, Rust and Zig providers measured independently into a Vyx caller."""
import argparse
import os
from pathlib import Path
import subprocess
import shlex
import sys
import tempfile

DCI_TOOL = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")
sys.path.insert(0, str(DCI_TOOL[1].parent))
import dcib


def main():
    parser = argparse.ArgumentParser()
    for name in ("compiler", "clang", "rustc", "zig"):
        parser.add_argument("--" + name, required=True)
    tools = parser.parse_args()
    vyxc = str(Path(tools.compiler).resolve())
    env = dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-dci-tools")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)

        def run(*args):
            return subprocess.run(args, cwd=root, check=True, capture_output=True, text=True, env=env)

        def write(name, source):
            (root / name).write_text(source, encoding="utf-8")

        def reject(provider, name, edit, diagnostic):
            contract = root / (provider + ".dcib")
            original = contract.read_bytes()
            changed = dcib.decode(original)
            edit(next(symbol for symbol in changed["exports"]["symbols"] if symbol["name"] == name))
            contract.write_bytes(dcib.encode(changed))
            try:
                result = subprocess.run([vyxc, provider + ".vyx", "--emit=obj", "-o", "invalid.o"],
                                        cwd=root, capture_output=True, text=True, env=env)
                assert result.returncode == 1 and diagnostic in result.stderr, (name, result.stderr)
            finally:
                contract.write_bytes(original)

        def change_view_lifetime(symbol):
            symbol["params"][0]["ownership"] = "borrow"
            for carrier in symbol["native_entry"]["params"]:
                if carrier["source_parameter"] == 0:
                    carrier["source_ownership"] = "borrow"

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
        write("borrow.rs", """pub fn byte_sum(a: &[u8]) -> i32 { a.iter().map(|v| *v as i32).sum() }
pub fn fill(a: &mut [u8], x: i32) -> i32 { a.fill(x as u8); a.len() as i32 }
""")
        write("actions.rs", """pub trait Transform {
    fn apply(&self, input: i32) -> i32;
    fn finish(&mut self, input: i32) -> i32;
}
pub fn dispatch(obj: &mut dyn Transform, n: i32) -> i32 {
    let first = obj.apply(n); obj.finish(first)
}
""")
        write("pair.zig", "pub const Pair = extern struct { a: i32, b: i32 };\n"
              """export fn zig_sum(p: Pair) i32 { return p.a +% p.b; }
const heap = @import("std").heap.page_allocator;
var count: i32 = 0;
export fn acquire(x: i32) ?*i32 {
    if (x == 0) return null;
    const p = heap.create(i32) catch return null;
    p.* = x; return p;
}
export fn recycle(p: *i32) void { heap.destroy(p); count += 1; }
export fn releases() i32 { return count; }
""")
        try:
            run(*DCI_TOOL, "adapter", "--language", "cpp", "add.hpp", "--toolchain", "clang",
                "--compiler", tools.clang, "--target", triple, "--extractor", tools.clang, "-o", "cpp.dcib")
            run(*DCI_TOOL, "adapter", "--language", "rust", "check.rs", "--compiler", tools.rustc,
                "--target", rust_target, "--namespace", "check", "-o", "rust.dcib")
            run(*DCI_TOOL, "adapter", "--language", "zig", "pair.zig", "--compiler", tools.zig,
                "--target", zig_target, "--namespace", "pair", "--resource", "acquire=recycle", "-o", "zig.dcib")
            run(*DCI_TOOL, "adapter", "--language", "rust", "borrow.rs", "--compiler", tools.rustc,
                "--target", rust_target, "--emit-views", "--native-lib-out", "borrow.a", "-o", "borrow.dcib")
            probe = run(tools.rustc, "--crate-type=staticlib", "--print=native-static-libs", "borrow.rs", "-o", "probe.a")
            native = next(line.partition("native-static-libs: ")[2] for line in probe.stderr.splitlines()
                          if "native-static-libs: " in line)
            libs = shlex.split(native)
            if "msvc" in rust_target:
                libs = [arg for lib in libs for arg in ["-Xlinker", lib]]
            run(*DCI_TOOL, "adapter", "--language", "rust", "actions.rs", "--compiler", tools.rustc,
                "--target", rust_target, "-o", "actions.dcib")
            bridge = run(*DCI_TOOL, "rust-trait-stub", "actions.dcib", "--producer", "actions.rs",
                         "--compiler", tools.rustc, "--function", "dispatch", "--module", "actions", "--output-dir", "api")
            archive = bridge.stdout.strip().splitlines()[-1]
            modules = ["--module-source", "api/actions.vyx"]
            for provider in ("cpp", "rust", "zig", "borrow"):
                run(*DCI_TOOL, "validate", "--strict", provider + ".dcib")
                contract = root / (provider + ".dcib")
                document = dcib.decode(contract.read_bytes())
                document["source"]["language"] = "foreign-producer"
                contract.write_bytes(dcib.encode(document))
                run(*DCI_TOOL, "convert", provider + ".dcib", "--module", provider + "_api", "-o", provider + ".vyx")
                modules.extend(["--module-source", provider + ".vyx"])
            write("main.vyx", """module client; use cpp_api; use rust_api; use zig_api; use borrow_api; use actions;
fn scale(context: rawptr, x: i32) -> i32 { return *(context as *i32) * x; }
fn finish(context: rawptr, x: i32) -> i32 { return *(context as *i32) + x; }
class Stateful : Transform {
    total: i32;
    override fn apply(&self, input: i32) -> i32 { return self.total * input; }
    override fn finish(&mut self, input: i32) -> i32 { self.total += input; return self.total; }
}
fn take_resource(x: i32) -> i32 {
    return match acquire(x) { case Some(item) => *(item.as_raw() as *i32), case None => 0, };
}
fn main() -> i32 {
    if (take_resource(0) != 0 || releases() != 0) { return 4; }
    if (take_resource(42) != 42 || releases() != 1) { return 5; }
    let base = 7;
    let cb = TransformCallbacks { context: ptr_from_ref(&base) as rawptr, on_apply: scale, on_finish: finish };
    if (dispatch(&cb, 5) != 42) { return 3; }
    var state = Stateful { total: 7 };
    var other = Stateful { total: 5 };
    if (dispatch_with(&mut state, 5) != 42 || state.total != 42 ||
        dispatch_with(&mut other, 3) != 20 || other.total != 20 ||
        dispatch_with(&mut state, 1) != 84 || state.total != 84) { return 6; }
    var data: [u8; 3] = [0, 255, 1];
    let empty: [u8; 0] = [];
    if (byte_sum(&data) != 256 || byte_sum(&empty) != 0) { return 1; }
    if (fill(&mut data, 3) != 3 || byte_sum(&data) != 9) { return 2; }
    let pair = Pair { a: 7, b: 12 };
    return cpp_add(rust_double(zig_sum(pair)), 4);
}""")
            run(vyxc, "main.vyx", *modules, "--emit=obj", "-o", "main.o")
            reject("borrow", "byte_sum", lambda s: s["native_entry"]["abi"]["parameters"][0].update(size=1),
                   "native entry ABI differs from the declaration")
            reject("borrow", "fill", change_view_lifetime, "native entry lifecycle differs from the source operation")
            reject("zig", "recycle", lambda s: s["params"][0].update(ownership="copy"),
                   "resource has no compatible lifecycle operation")
            reject("zig", "acquire", lambda s: s["return"]["type"].update(nullable=False),
                   "storage or lifecycle plan differs from the declaration")
            run(tools.clang, "-c", "add.cpp", "-o", "cpp.o")
            run(tools.rustc, "--crate-type=lib", "-Cpanic=abort", "-Copt-level=2", "--emit=obj", "check.rs", "-o", "rust.o")
            run(tools.zig, "build-obj", "-O", "ReleaseFast", "-target", zig_target, "pair.zig", "-femit-bin=zig.o")
            run(tools.clang, "main.o", "cpp.o", "rust.o", "zig.o", "borrow.a", archive, *libs, "-o", "client.exe")
        except subprocess.CalledProcessError as error:
            raise RuntimeError(f"{error.cmd}: {error.stdout}{error.stderr}") from error
        for contract in root.glob("*.dcib"):
            contract.unlink()
        result = subprocess.run([root / "client.exe"], cwd=root, env=env)
        assert result.returncode == 42, result.returncode


if __name__ == "__main__":
    main()
