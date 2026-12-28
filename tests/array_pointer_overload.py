"""Runtime and diagnostic tests for overload-safe array-to-pointer decay."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

SOURCE = """
fn sum(p:*i32)->i32 { return p[0]+p[1]+p[2]; }
fn write_first(p:*i32)->void { p[0]=42; }
fn first<T>(p:*T)->T { return *p; }
fn pick(x:[i32;3])->i32 { return 10; }
fn pick(x:*i32)->i32 { return 20; }
fn generic_choice<T>(x:T)->i32 { return 30; }
fn generic_choice(x:*i32)->i32 { return 40; }
fn overloaded<T>(p:*T)->T { return *p; }
fn overloaded(p:bool)->i32 { return 0; }
fn pointed(x:*i32)->i32 { return *x; }
fn pointed(x:bool)->i32 { return 0; }
fn main()->i32 {
    var a:[i32;3]=[10,20,12];
    if (sum(a)!=42 || sum([10,20,12])!=42) { return 1; }
    if (first(a)!=10 || first([10,20,12])!=10) { return 2; }
    if (first::<i32>(a)!=10 || first::<i32>([10,20,12])!=10) { return 3; }
    if (pick(a)!=10 || pick([10,20,12])!=10) { return 4; }
    if (generic_choice(a)!=30 || generic_choice([10,20,12])!=30) { return 5; }
    if (overloaded(a)!=10 || overloaded([10,20,12])!=10) { return 6; }
    if (pointed(a)!=10 || pointed([10,20,12])!=10) { return 7; }
    write_first(a);
    if (a[0]!=42) { return 8; }
    return 42;
}
"""
NEGATIVE = {
    "wrong_concrete_pointer": "fn f(p:*i64)->i32 { return 0; } fn f(p:bool)->i32 { return 0; } fn main()->i32 { let a=[1,2]; return f(a); }",
    "wrong_explicit_pointer": "fn f<T>(p:*T)->T { return *p; } fn main()->i32 { let a=[1,2]; return f::<i64>(a) as i32; }",
    "nested_not_flattened": "fn f(p:*i32)->i32 { return 0; } fn f(p:bool)->i32 { return 0; } fn main()->i32 { let a=[[1,2],[3,4]]; return f(a); }",
    "empty_named": "fn f(p:*i32)->i32 { return 0; } fn f(p:bool)->i32 { return 0; } fn main()->i32 { let a:[i32;0]=[]; return f(a); }",
}


def verify(compiler, root):
    env = dict(os.environ, VYX_STDLIB=str(Path(__file__).resolve().parents[1] / "stdlib"))

    def run(command):
        return subprocess.run(list(map(str, command)), cwd=root, env=env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)

    file = root / "overload.vyx"
    file.write_text(SOURCE, encoding="utf-8")
    for optimization in ("-O0", "-O2"):
        exe = root / ("overload" + optimization[1:] + (".exe" if os.name == "nt" else ""))
        built = run([compiler, file, "--jobs", "1", optimization, "--emit=exe", "-o", exe])
        assert built.returncode == 0, (optimization, built.stdout)
        result = run([exe])
        assert result.returncode == 42, (optimization, result.returncode, result.stdout)
    for name, text in NEGATIVE.items():
        file = root / (name + ".vyx")
        file.write_text(text, encoding="utf-8")
        failed = run([compiler, file, "--jobs", "1", "--emit=mir"])
        assert failed.returncode == 1 and "error[" in failed.stdout, (name, failed.returncode, failed.stdout)
        assert re.search(r"no matching overload|type mismatch|expected|element|empty", failed.stdout, re.I), (name, failed.stdout)
    print("array-pointer overload: 2 native executions; exact/generic precedence, inference, literal/named input, aliasing; 4 type rejections PASS")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler", required=True, type=Path)
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-pointer-overload-") as tmp:
        verify(a.compiler.resolve(strict=True), Path(tmp))


if __name__ == "__main__":
    main()
