"""Check numeric promotion, MLIR lowering and NVPTX kernels through the SDK."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


TESTS = Path(__file__).resolve().parent


def run(args, cwd, env, status=0):
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == status, (args, result.returncode, result.stdout, result.stderr)
    return result.stdout + result.stderr


def cpu(root, compiler, env):
    suffix = ".exe" if os.name == "nt" else ""
    for test in ("numeric_widths", "shaped_data"):
        for optimization in ("-O0", "-O2"):
            exe = root / (test + suffix)
            run([compiler, TESTS / (test + ".vyx"), optimization, "--emit=exe", "-o", exe], root, env)
            run([exe], root, env, status=42)

    mlir = root / "shaped.mlir"
    llvm = root / "shaped.ll"
    run([compiler, TESTS / "shaped_data.vyx", "--emit=mlir", "-o", mlir], root, env)
    text = mlir.read_text()
    for op in ("linalg.matmul", "linalg.batch_matmul", "linalg.generic", "math.fma", "math.exp"):
        assert op in text, op
    run([compiler, "opt", mlir, "--emit=llvm", "-O2", "-o", llvm], root, env)
    text = llvm.read_text()
    assert "llvm.fma.f32" in text and "llvm.exp.f64" in text

    source = root / "invalid.vyx"
    integer_overloads = "fn f(x: i32) -> i32 {return 1;} fn f(x: i64) -> i32 {return 2;}"
    tied_overloads = "fn f(x: i64) -> i32 {return 1;} fn f(x: i128) -> i32 {return 2;}"
    ties_by_count = ("fn f(x: i64, y: i32) -> i32 {return 1;} "
                     "fn f(x: i32, y: i128, unused: i32 = 0) -> i32 {return 2;}")
    for code, diagnostic in (
        (integer_overloads + "fn main() -> i32 {return f(1.0);}", "no matching overload"),
        (integer_overloads + "const BAD = f(1.0);", "no matching overload"),
        (tied_overloads + "fn main() -> i32 {return f(1i32);}", "ambiguous overload"),
        (tied_overloads + "const BAD = f(1i32);", "ambiguous overload"),
        (ties_by_count + "fn main() -> i32 {return f(1i32, 2i32);}", "ambiguous overload"),
        ("fn f(x: i32) -> i32 {return x;} fn main() -> i32 {return f(2147483648i64);}", "implicit integer conversion"),
        ("fn f(x: f32) -> i32 {return 0;} fn main() -> i32 {return f(1i32);}", "expected f32"),
        ("const BAD = 340282366920938463463374607431768211456u128;", "integer literal out of range"),
        ("const BAD = 0x100000000000000000000000000000000u128;", "integer literal out of range"),
        ("const BAD = 170141183460469231731687303715884105727i128 + 1i128;", "constant overflow"),
        ("const BAD = 1u128 / 0u128;", "division by zero"),
        ("const BAD = -2i128 + 1u128;", "constant overflow"),
        ("fn bad(a: matrix<f32,2,3>, b: matrix<f32,4,2>) -> void { matmul(a,b); }", "inner dimensions"),
        ("fn bad(a: tensor<f32,2,2,3>, b: tensor<f32,3,3,2>) -> void { matmul(a,b); }", "batch dimensions"),
        ("fn bad(a: vector<i32,3>) -> void { softmax(a); }", "floating-point elements"),
        ("fn bad(a: vector<f32,0>) -> void {}", "positive"),
        ("fn bad(a: matrix<f32,3>) -> void {}", "matrix requires two"),
        ("fn bad() -> void { let x: vector<i32,2> = [1,2,3]; }", "length mismatch"),
        ("fn bad() -> void { let x: vector<i32,3> = [1,2]; }", "length mismatch"),
        ("fn bad() -> void { let x: matrix<i32,2,2> = [[1],[2,3]]; }", "length mismatch"),
        ("fn bad(a: vector<f32,2>, b: vector<f32,3>) -> void { a + b; }", "length mismatch"),
        ("fn bad(a: tensor<String,2,2>) -> void {}", "numeric element type"),
    ):
        source.write_text(code, encoding="utf-8")
        error = run([compiler, source, "--emit=mir", "-o", root / "invalid.mir"], root, env, status=1)
        assert diagnostic in error, error


def gpu(root, compiler, env, hardware=False):
    (root / "Vyx.toml").write_text(
        '[project]\nname = "gpu_data"\ndefault = "gpu"\n'
        '[targets.gpu]\nkind = "nvptx"\nsources = ["gpu_shaped_data.vyx"]\n'
        'kernels = ["multiply", "activate", "normalize", "fused", "normalize_double"]\n',
        encoding="utf-8",
    )
    shutil.copyfile(TESTS / "gpu_shaped_data.vyx", root / "gpu_shaped_data.vyx")
    receipt = root / "artifact.txt"
    run([compiler, "build", "--target-cpu", "sm_75", "--artifact-file", receipt], root, env)
    artifact = Path(receipt.read_text().strip())
    ptx = artifact.read_text()
    for kernel in ("multiply", "activate", "normalize", "fused", "normalize_double"):
        assert re.search(rf"\.entry\s+{kernel}\(", ptx), kernel
    for instruction in ("%tid.x", "%ctaid.x", "ex2.approx.f32", "fma.rn.f32", "fma.rn.f64"):
        assert instruction in ptx, instruction
    ptxas = env.get("VYX_TEST_PTXAS") or shutil.which("ptxas")
    if ptxas:
        run([ptxas, "-arch=sm_75", artifact, "-o", root / "gpu.cubin"], root, env)

    exe = root / ("gpu_client.exe" if os.name == "nt" else "gpu_client")
    libraries = [] if os.name == "nt" else ["-ldl", "-lm"]
    run([env["VYX_CLANG"], "-std=c11", "-O2", "-I", artifact.parent,
         TESTS / "gpu_shaped_data.c", *libraries, "-o", exe], root, env)
    if not hardware:
        print("PTX and host launcher verified without loading the CUDA driver.")
        return
    result = subprocess.run([exe], cwd=root, env=env, timeout=30)
    if result.returncode == 77:
        print("PTX checked. CUDA hardware unavailable.")
    else:
        assert result.returncode == 0, result
        print("All five shaped data kernels passed on CUDA hardware.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--hardware", action="store_true")
    parser.add_argument("--clang")
    parser.add_argument("--cmake")
    parser.add_argument("--ninja")
    options = parser.parse_args()
    environment = dict(os.environ)
    for tool in ("clang", "cmake", "ninja"):
        value = getattr(options, tool)
        if value:
            environment["VYX_" + tool.upper()] = value
    with tempfile.TemporaryDirectory(prefix="vyx-data-") as scratch:
        if options.gpu:
            gpu(Path(scratch), options.compiler.resolve(strict=True), environment, options.hardware)
        else:
            cpu(Path(scratch), options.compiler.resolve(strict=True), environment)
