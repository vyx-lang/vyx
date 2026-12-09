"""Cross-language linkage and independent verification of Vyx scalar DCIB bindings."""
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
            "--toolchain", "clang", "--compiler", args.clang, "--extractor", args.clang, "-o", "ticks.dcib")
        run(sys.executable, SDK / "dci.py", "convert", "ticks.dcib", "--module", "measured", "-o", "ticks.vyx")
        write("ticks.cpp", '#include "provider.hpp"\nextern "C" int ticks(int value) noexcept {return value+1;}')
        write("ticks_client.vyx", "module TicksClient; use measured; fn main() -> i32 {return ticks(41);}")
        run(compiler, "ticks_client.vyx", "--module-source", "ticks.vyx", "--emit=obj", "-o", "ticks_client.o")
        run(args.clang, "ticks.cpp", "ticks_client.o", "-o", "ticks.exe")
        run(root / "ticks.exe", expected=42)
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
