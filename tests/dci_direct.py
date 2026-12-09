"""Cross-language linkage and independent verification of Vyx Direct DCIB bindings."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SDK = Path(__file__).resolve().parents[1] / "tools/dci"
sys.path.insert(0, str(SDK))
import dcib


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--clang", required=True)
    args = parser.parse_args()
    triple = subprocess.check_output([args.clang, "-dumpmachine"], text=True).strip()
    compiler = args.compiler.resolve()
    env = dict(os.environ, VYX_PYTHON=sys.executable)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def run(*argv, expected=0, diagnostic=None):
            proc = subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True)
            assert proc.returncode == expected, (argv, proc.returncode, proc.stdout, proc.stderr)
            if diagnostic:
                assert diagnostic in proc.stderr, (diagnostic, proc.stderr)

        def write(path, source):
            (root / path).write_text(source, encoding="utf8")

        provider = ('module arithmetic; '
                    'fn helper(x: i32) -> i32 { return x + 1; } '
                    '@[dci_export(symbol="native_sum")] pub fn add(x: i32, y: i32) -> i32 '
                    '{ return helper(x) + y; }')
        write("provider.vyx", provider)
        env["VYX_PYTHON"] = str(root / "no-python")
        run(compiler, "provider.vyx", "--emit=dcib", "-o", "math.dcib")
        env["VYX_PYTHON"] = sys.executable
        contract = root / "math.dcib"
        blob = contract.read_bytes()
        doc = dcib.decode(blob)
        # Contract export must measure the selected target even on a different host.
        cross = dict(env, VYX_TARGET_TRIPLE="aarch64-unknown-linux-gnu",
                     VYX_TARGET_LAYOUT="64,8,1,2,4,8,4,8,0")
        subprocess.run([compiler, "provider.vyx", "--emit=dcib", "-o", "cross.dcib"],
                       cwd=root, env=cross, check=True)
        target = dcib.decode((root / "cross.dcib").read_bytes())["target"]
        assert (target["triple"], target["pointer_width"]) == ("aarch64-unknown-linux-gnu", 64), target
        assert [s["link_name"] for s in doc["exports"]["symbols"]] == ["native_sum"]
        run(compiler, "dci", "validate", "--strict", "math.dcib")
        run(sys.executable, SDK / "dci.py", "convert", "math.dcib", "--module", "foreign",
            "-o", "api.vyx")
        run(compiler, "provider.vyx", "--emit=obj", "-o", "provider.o")
        write("c_client.c", "extern int native_sum(int,int); int main(void){return native_sum(29,12);}")
        run(args.clang, "c_client.c", "provider.o", "-o", "c_client.exe")
        run(root / "c_client.exe", expected=42)
        write("client.vyx", "module Client; use foreign; fn main() -> i32 { return add(29, 12); }")
        run(compiler, "client.vyx", "--module-source", "api.vyx", "--emit=obj", "-o", "client.o")
        write("c_impl.c", "int native_sum(int x,int y){return x+y+1;}")
        run(args.clang, "c_impl.c", "client.o", "-o", "vy_client.exe")
        run(root / "vy_client.exe", expected=42)
        (root / "interfaces").mkdir()
        run(compiler, "api.vyx", "--emit=vyi", "-o", "interfaces/foreign.vyi")
        run(compiler, "client.vyx", "--interface", "interfaces/foreign.vyi", "--emit=obj", "-o", "client.o")
        run(compiler, "api.vyx", "--emit=mlir", "-o", "math.dcib", expected=1, diagnostic="overwrite DCI contract")
        assert contract.read_bytes() == blob
        write("provider.hpp", 'extern "C" int ticks(int value) noexcept;')
        run(sys.executable, SDK / "dci.py", "adapter", "--language", "cpp", "provider.hpp",
            "--toolchain", "clang", "--compiler", args.clang, "--target", triple, "--extractor", args.clang, "-o", "ticks.dcib")
        run(sys.executable, SDK / "dci.py", "convert", "ticks.dcib", "--module", "measured", "-o", "ticks.vyx")
        write("ticks.cpp", '#include "provider.hpp"\nextern "C" int ticks(int value) noexcept {return value+1;}')
        write("ticks_client.vyx", "module TicksClient; use measured; fn main() -> i32 {return ticks(41);}")
        run(compiler, "ticks_client.vyx", "--module-source", "ticks.vyx", "--emit=obj", "-o", "ticks_client.o")
        run(args.clang, "ticks.cpp", "ticks_client.o", "-o", "ticks.exe")
        run(root / "ticks.exe", expected=42)
        write("ptr.vyx", '''module Pointer;
@[dci_export(symbol="update_word")] pub fn increment(p: *i32) -> *i32 {
    *p = *p + 1; return p;
}
@[dci_export(symbol="echo_address")] pub fn address(p: rawptr) -> rawptr { return p; }
''')
        run(compiler, "ptr.vyx", "--emit=dcib", "-o", "ptr.dcib")
        run(compiler, "dci", "validate", "--strict", "ptr.dcib")
        run(compiler, "ptr.vyx", "--emit=obj", "-o", "ptr.o")
        write("ptr_client.c", '''extern int *update_word(int *);
extern void *echo_address(void *);
int main(void) {
    int n = 41;
    return echo_address(0) == 0 && echo_address(&n) == &n && update_word(&n) == &n ? n : 1;
}''')
        run(args.clang, "ptr_client.c", "ptr.o", "-o", "ptr_client.exe")
        run(root / "ptr_client.exe", expected=42)
        run(compiler, "dci", "convert", "ptr.dcib", "--module", "ptrapi", "-o", "ptr_api.vyx")
        run(compiler, "ptr_api.vyx", "--emit=vyi", "-o", "interfaces/ptr_api.vyi")
        write("ptr.hpp", '''extern "C" int* increment(int* value) noexcept;
extern "C" void* address(void* value) noexcept;
/* dci-ownership
{"increment(int*)":{"parameters":{"0":"borrow_mut"},"return":"borrow"},
 "address(void*)":{"parameters":{"0":"borrow"},"return":"borrow"}}
dci-ownership-end */''')
        run(compiler, "dci", "adapter", "--language", "cpp", "ptr.hpp", "--toolchain", "clang",
            "--compiler", args.clang, "--target", triple, "--extractor", args.clang, "-o", "measured.dcib")
        run(compiler, "dci", "convert", "measured.dcib", "--module", "ptrapi", "-o", "measured.vyx")
        write("ptr_client.vyx", '''module PtrClient; use ptrapi;
extern "C" { fn word() -> *i32; }
fn main() -> i32 {
    let p = word(); let q = increment(p);
    if (q != p) { return 1; }
    if (address(q as rawptr) != p as rawptr) { return 2; }
    return *p;
}''')
        write("word.c", "static int value = 41; int *word(void) { return &value; }")
        run(compiler, "ptr_client.vyx", "--interface", "interfaces/ptr_api.vyi", "--emit=obj", "-o", "peer.o")
        run(args.clang, "word.c", "peer.o", "ptr.o", "-o", "peer.exe")
        run(root / "peer.exe", expected=42)
        write("ptr_impl.c", "int *increment(int *p) { ++*p; return p; } void *address(void *p) { return p; }")
        run(compiler, "ptr_client.vyx", "--module-source", "measured.vyx", "--emit=obj", "-o", "peer.o")
        run(args.clang, "word.c", "ptr_impl.c", "peer.o", "-o", "peer.exe")
        run(root / "peer.exe", expected=42)
        ptr_blob = (root / "ptr.dcib").read_bytes()
        for key, bad_value in (("ownership", "move"), ("lowered_size", 1), ("pointee", "u32"),
                               ("nullable", False), ("const_result", True)):
            changed = dcib.decode(ptr_blob)
            sym = next(s for s in changed["exports"]["symbols"] if s["name"] == "increment")
            param = sym["params"][0]
            if key == "lowered_size":
                sym["abi"]["parameters"][0]["size"] = bad_value
            elif key == "pointee":
                param["type"]["pointee"]["name"] = bad_value
            elif key == "const_result":
                sym["return"]["type"]["pointee_const"] = bad_value
            elif key == "nullable":
                param["type"]["nullable"] = bad_value
            else:
                param[key] = bad_value
            (root / "ptr.dcib").write_bytes(dcib.encode(changed))
            run(compiler, "ptr_api.vyx", expected=1, diagnostic="DCI signature missing")
        original = (root / "api.vyx").read_text(encoding="utf8")
        write("api.vyx", original.replace("y: i32", "y: u32"))
        run(compiler, "api.vyx", expected=1, diagnostic="DCI signature missing")
        write("api.vyx", original)
        contract.write_bytes(blob[:-1])
        run(compiler, "api.vyx", expected=1, diagnostic="payload length")
        for key in ("abi", "abi_family", "object_format"):
            changed = dcib.decode(blob)
            changed["target"][key] = "incompatible"
            contract.write_bytes(dcib.encode(changed))
            run(compiler, "api.vyx", expected=1, diagnostic="target mismatch")
        doc["target"]["pointer_width"] = 32 if doc["target"]["pointer_width"] == 64 else 64
        contract.write_bytes(dcib.encode(doc))
        run(compiler, "api.vyx", expected=1, diagnostic="target mismatch")
        contract.write_bytes(blob)
        write("provider.vyx", 'module arithmetic; extern "C" {fn ext(x: i32) -> i32;} '
              '@[dci_export] pub fn call(x: i32) -> i32 {return ext(x);}')
        run(compiler, "provider.vyx", "--emit=dcib", "-o", "math.dcib",
            expected=1, diagnostic="unproven")
        assert contract.read_bytes() == blob


if __name__ == "__main__":
    main()
