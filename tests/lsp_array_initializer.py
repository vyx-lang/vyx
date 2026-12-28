"""Real LSP and fmt acceptance for brace arrays and typed-new initialization."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from lsp_autoimport import Editor, position, text_edits
from lsp_highlight import decode, check

MANIFEST = """[project]
name="array_initializer_lsp"
default="app"
[targets.app]
kind="exe"
sources=["main.vyx"]
"""
SOURCE = """module app;
struct Record { value:i32 }
fn first(a:[i32;3])->i32 { return a[0]; }
fn main()->i32 {
    let seed=10;
    let zeros:[i32,9]={0};
    let empty:[i32,3]={};
    let values:[i32,3]={seed,2};
    let matrix:[[i32,3],2]={{1},{2,3}};
    let previous:[i32;3]=[1,2,3];
    let record=Record {value:1};
    let scalar=new::<i32>();
    let heap=new::<i32>(7,count:3);
    let fill=new::<[i32,3]>(7);
    let allocated=new::<i32>(count:3);
    let bysize=new::<i32>(7,size:2);
    // comment near initializer
    let comments:[i32,3]={1, /* retain */ 2};
    let repeated=[seed;3];
    let square:[i32;3]=[seed];
    let got=first(values);
    if (got!=10 || zeros[8]!=0 || empty[2]!=0 || values[2]!=0 || matrix[0][1]!=0 ||
        matrix[1][1]!=3 || previous[2]!=3 || record.value!=1 || *scalar!=0 || heap[2]!=7 ||
        fill[0][2]!=7 || allocated[2]!=0 || bysize[1]!=7 || comments[2]!=0 || repeated[2]!=10 || square[2]!=0) { return 1; }
    delete(scalar);
    delete(heap);
    delete(fill);
    delete(allocated);
    delete(bysize);
    return 0;
}
"""


def verify(compiler, root, env):
    file = root / "main.vyx"
    file.write_bytes(SOURCE.encode("utf-8"))
    (root / "Vyx.toml").write_text(MANIFEST, encoding="utf-8")
    ed = Editor(compiler, root, dict(env, VYX_LSP_WORKERS="1"))
    try:
        ed.open(file)
        uri = ed.source_uri(file)
        diag = ed.diagnostics(uri, 1)
        assert diag == [], diag

        def rpc(method, source, marker):
            packet = ed.req(method, {"textDocument": {"uri": uri},
                                      "position": position(source, marker)})
            assert "result" in packet, packet
            return packet["result"]

        hover = rpc("textDocument/hover", SOURCE, "={se")
        assert "i32" in json.dumps(hover), hover
        signature = rpc("textDocument/signatureHelp", SOURCE, "let got=first(")
        formal = signature["signatures"][signature["activeSignature"]]["parameters"][0]["label"]
        assert "[i32;3]" in re.sub(r"\s", "", formal), signature
        hi = ed.req("textDocument/semanticTokens/full", {"textDocument": {"uri": uri}})["result"]
        legend = ed.capabilities["semanticTokensProvider"]["legend"]
        rows = decode(SOURCE, hi["data"], legend)
        check(rows, "seed", "variable", 4, "declaration")
        check(rows, "seed", "variable", 7)
        check(rows, "zeros", "variable", 5, "declaration")
        check(rows, "0", "number", 5)
        check(rows, "i32", "type", 7)
        check(rows, "i32", "type", 13)

        # A scalar expression within a partial brace initializer must recover
        # from real checked source, not a fabricated array-specific name list.
        partial = SOURCE.replace("={seed,2}", "={se,2}")
        version = ed.change(file, partial)
        assert any("se" in d["message"] for d in ed.diagnostics(uri, version))
        items = rpc("textDocument/completion", partial, "={se")
        if isinstance(items, dict):
            items = items["items"]
        seed = next(item for item in items if item["label"] == "seed")
        assert seed["detail"] == "i32", seed
        selected = text_edits(partial, [seed["textEdit"]])
        assert selected == SOURCE, (selected, SOURCE)
        version = ed.change(file, selected)
        assert ed.diagnostics(uri, version) == []

        fmt_params = {"textDocument": {"uri": uri},
                      "options": {"tabSize": 4, "insertSpaces": True}}
        formatted = text_edits(selected, ed.req("textDocument/formatting", fmt_params)["result"])
        assert "let zeros: [i32, 9] = {0};" in formatted, formatted
        assert "let empty: [i32, 3] = {};" in formatted, formatted
        assert "let values: [i32, 3] = {seed, 2};" in formatted, formatted
        assert "let matrix: [[i32, 3], 2] = {{1}, {2, 3}};" in formatted, formatted
        assert "let repeated = [seed; 3];" in formatted, formatted
        assert "let square: [i32; 3] = [seed];" in formatted, formatted
        assert "/* retain */" in formatted and "// comment near initializer" in formatted
        # True old statement/record blocks remain line-broken.
        assert "struct Record {\n    value: i32\n}" in formatted, formatted
        assert "= Record {\n" in formatted, formatted
        version = ed.change(file, formatted)
        assert ed.diagnostics(uri, version) == []
        assert ed.req("textDocument/formatting", fmt_params)["result"] == []
        assert file.read_bytes() == SOURCE.encode("utf-8")
    finally:
        ed.finish()
        ed.close()

    raw = SOURCE.encode("utf-8")
    fmt = subprocess.run([str(compiler), "fmt", "-"], input=raw, cwd=root,
                         env=env, capture_output=True, timeout=60)
    assert fmt.returncode == 0 and fmt.stdout == formatted.encode("utf-8"), fmt.stderr
    second = subprocess.run([str(compiler), "fmt", "-"], input=fmt.stdout, cwd=root,
                            env=env, capture_output=True, timeout=60)
    assert second.returncode == 0 and second.stdout == fmt.stdout, second.stderr
    file.write_bytes(fmt.stdout)
    result = subprocess.run([str(compiler), "run", "--manifest", str(root/"Vyx.toml"),
                             "--target", "app", "-j", "1"], cwd=root, env=env,
                            capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
    print("array initializer LSP diagnostic, semantic tokens, hover, completion, signature, CLI/LSP fmt parity, idempotence and native run PASS")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler", required=True, type=Path)
    p.add_argument("--clang")
    a = p.parse_args()
    env = dict(os.environ)
    if a.clang:
        env["VYX_CLANG"] = a.clang
    with tempfile.TemporaryDirectory(prefix="vyx-array-initializer-lsp-") as tmp:
        verify(a.compiler.resolve(strict=True), Path(tmp), env)


if __name__ == "__main__":
    main()
