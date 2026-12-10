"""Build SDK clients through package resolution, module interfaces and native linkage."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def verify(compiler, root):
    tests = Path(__file__).resolve().parent
    config = """[project]
name = "sdk_client"
default = "vec"

[dependencies]
scheduler = "std:tasks"
collections = "std:collections"
reflection = { sdk = "std:std", version = "0.1.0" }
"""
    env = dict(os.environ)
    env.pop("VYX_STDLIB", None)

    def run(*args, status=0):
        result = subprocess.run([compiler, *args], cwd=root, env=env,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode != status:
            raise AssertionError(f"{args} returned {result.returncode}\n{result.stdout}")
        return result.stdout

    targets = {"tasks": ["scheduler"], "vec": ["collections"], "dict": ["collections"], "reflect": ["reflection"],
               "inventory": ["collections", "reflection"]}
    for target, deps in targets.items():
        file = f"stdlib_{target}.vyx"
        shutil.copyfile(tests / file, root / file)
        config += f'\n[targets.{target}]\nsources = ["{file}"]\ndeps = {json.dumps(deps)}\n'
    manifest = root / "Vyx.toml"
    manifest.write_text(config, encoding="utf-8")
    graph = json.loads(run("metadata"))
    assert {edge["sdk"] for edge in graph["edges"]} == {"std:collections", "std:std", "std:tasks"}
    lock = (root / "Vyx.lock").read_bytes()
    assert str(tests.parent).encode() not in lock
    # A moved SDK can consume the same lockfile.
    relocated = root / "SDK sources"
    shutil.copytree(tests.parent / "stdlib", relocated)
    env["VYX_STDLIB"] = str(relocated)
    for target in targets:
        run("run", "--target", target, "--locked", status=42)
    assert lock == (root / "Vyx.lock").read_bytes()
    # Public element references must keep the vector borrowed across growth.
    invalid = root / "borrow.vyx"
    invalid.write_text("""module borrower; use std.collections;
fn invalid(v: &mut Vec<i32>) -> i32 {
    let item = v.at(0); v.push(42); return *item;
}
""", encoding="utf-8")
    sources = [arg for path in sorted((relocated / "collections").glob("*.vyx"))
               for arg in ("--module-source", str(path))]
    assert "borrow" in run(invalid, *sources, "--emit=mlir", status=1).lower().split(": ", 1)[-1]
    task_source = relocated / "tasks" / "tasks.vyx"
    for body, diagnostic in (
        ("async fn f(v: &mut i32)->i32 { yieldNow(); return *v; } "
         "fn main()->i32 { var x=1; return await f(&mut x); }", "borrow"),
        ("async fn f()->i32 { return 1; } "
         "fn main()->i32 { let x=f(); let a=await x; return await x; }", "moved"),
        ("fn main()->i32 { return await 12; }", "await requires"),
    ):
        invalid.write_text("module invalid; use std.tasks; " + body, encoding="utf-8")
        assert diagnostic in run(invalid, "--module-source", task_source, "--emit=mlir", status=1)
    # The parser lowers async signatures and task entries before type checking.
    # Report errors against the original source, even for a single-line body.
    body = "async fn invalid() -> i32 { return await 123; }"
    invalid.write_text("module invalid; use std.tasks;\n" + body, encoding="utf-8")
    error = run(invalid, "--module-source", task_source, "--emit=mlir", status=1)
    assert f":2:{body.index(';') + 1}: await requires" in error
    manifest.write_text(config.replace('sdk = "std:std"', 'sdk = "std:std", path = "."'), encoding="utf-8")
    assert "dependency source" in run("metadata", status=1)
    manifest.write_text(config.replace("std:collections", "std:missing"), encoding="utf-8")
    assert "SDK package is not installed" in run("metadata", status=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-stdlib-") as scratch:
        verify(args.compiler.resolve(strict=True), Path(scratch))
