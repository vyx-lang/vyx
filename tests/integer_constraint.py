"""Sealed builtin Integer: native generic specialization and real LSP."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

from lsp_autoimport import Editor, position, text_edits

TYPES = ("i8", "i16", "i32", "i64", "i128", "isize",
         "u8", "u16", "u32", "u64", "u128", "usize")
HEADER = """module app;
fn inc<T>(x:T)->T where T: Integer {
    var y=x;
    y+=1 as T;
    return y;
}
struct Count<T> where T: Integer { value:T }
impl<T> Count<T> where T: Integer {
    fn read(&self)->T { return self.value; }
}
fn main()->i32 {
"""
SOURCE = HEADER + "".join(
    f"    if(inc::<{ty}>(41 as {ty})!=42 as {ty}){{return 1;}}\n"
    for ty in TYPES
) + "    let c=Count<u64>{value:42u64};\n    if(c.read()!=42u64){return 2;}\n    return 0;\n}\n"
MANIFEST = """[project]
name="integer_constraint"
default="app"
[targets.app]
kind="exe"
sources=["main.vyx"]
"""
NEGATIVE = {
    "float": "fn f<T>(x:T)->T where T:Integer { x } fn main()->i32 { let z=f(1.0); return 0; }",
    "bool": "fn f<T>(x:T)->T where T:Integer { x } fn main()->i32 { let z=f(true); return 0; }",
    "char": "fn f<T>(x:T)->T where T:Integer { x } fn main()->i32 { let z=f('a'); return 0; }",
    "record": "struct R{n:i32} fn f<T>(x:T)->T where T:Integer{x} fn main()->i32 {let z=f(R{n:1});return 0;}",
    "fake_impl": "struct R{n:i32} impl Integer for R{} fn main()->i32{return 0;}",
    "fake_generic_impl": "struct R<T>{n:T} impl<T> Integer for R<T>{} fn main()->i32{return 0;}",
    "fake_class": "class R:Integer{} fn main()->i32{return 0;}",
    "fake_trait": "trait R:Integer{} fn main()->i32{return 0;}",
    "fake_declaration": "trait Integer{} fn main()->i32{return 0;}",
    "dyn": "fn f(x:&dyn Integer)->i32{return 0;} fn main()->i32{return 0;}",
}


def verify(compiler, root, env):
    file = root / "main.vyx"
    file.write_text(SOURCE, encoding="utf-8")
    (root / "Vyx.toml").write_text(MANIFEST, encoding="utf-8")
    result = subprocess.run([str(compiler), "run", "--manifest", str(root/"Vyx.toml"),
                             "--target", "app", "-j", "1"], cwd=root, env=env,
                             capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
    for name, bad in NEGATIVE.items():
        negative = root / (name + ".vyx")
        negative.write_text(bad, encoding="utf-8")
        result = subprocess.run([str(compiler), str(negative), "--jobs", "1", "--emit=mir"],
                                cwd=root, env=env, capture_output=True, encoding="utf-8",
                                errors="replace", timeout=90)
        assert result.returncode != 0 and "error[" in result.stderr, (name, result.stdout, result.stderr)
        assert re.search(r"Integer|trait|constraint", result.stderr), (name, result.stderr)
    ed = Editor(compiler, root, dict(env, VYX_LSP_WORKERS="1"))
    try:
        ed.open(file)
        uri = ed.source_uri(file)
        diag = ed.diagnostics(uri, 1)
        assert diag == [], diag
        hover = ed.req("textDocument/hover", {"textDocument": {"uri": uri},
                       "position": position(SOURCE, "where T: Inte")})["result"]
        assert all(ty in hover["contents"]["value"] for ty in TYPES), hover
        assert "sealed" in hover["contents"]["value"], hover
        partial = SOURCE.replace("where T: Integer", "where T: Int", 1)
        ed.change(file, partial)
        items = ed.req("textDocument/completion", {"textDocument": {"uri": uri},
                       "position": position(partial, "where T: Int")})["result"]
        if isinstance(items, dict):
            items = items["items"]
        integer = next(item for item in items if item["label"] == "Integer")
        assert integer["kind"] == 8 and "sealed" in integer["detail"], integer
        selected = text_edits(partial, [integer["textEdit"]])
        assert selected == SOURCE, selected
        version = ed.change(file, selected)
        assert ed.diagnostics(uri, version) == []
        # Integer has no invented definition location in an artificial file.
        definition = ed.req("textDocument/definition", {"textDocument": {"uri": uri},
                            "position": position(SOURCE, "where T: Inte")})["result"]
        assert not definition, definition
        not_bound = SOURCE.replace("var y=x;", "var y=Int;")
        ed.change(file, not_bound)
        items = ed.req("textDocument/completion", {"textDocument": {"uri": uri},
                       "position": position(not_bound, "var y=Int")})["result"]
        if isinstance(items, dict):
            items = items["items"]
        assert not any(item["label"] == "Integer" for item in items), items
    finally:
        ed.finish()
        ed.close()
    print("Integer constraint: all 12 scalar instantiations, sealed rejection cases, LSP hover/completion/no-fake-definition PASS")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler", required=True, type=Path)
    p.add_argument("--clang")
    a = p.parse_args()
    env = dict(os.environ)
    if a.clang:
        env["VYX_CLANG"] = a.clang
    with tempfile.TemporaryDirectory(prefix="vyx-integer-constraint-") as tmp:
        verify(a.compiler.resolve(strict=True), Path(tmp), env)


if __name__ == "__main__":
    main()
