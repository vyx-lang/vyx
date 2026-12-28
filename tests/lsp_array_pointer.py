"""Array-pointer contextual initialization must remain coherent with real LSP."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from lsp_autoimport import Editor, position, text_edits
from lsp_member_completion import filled

MANIFEST = """[project]
name="array_pointer_lsp"
default="app"
[targets.app]
kind="exe"
sources=["main.vyx"]
"""
SOURCE = """module app;
fn sum(p: *i32) -> i32 { return p[0]+p[1]+p[2]; }
fn main() -> i32 {
    let ptr_values: *i32 = [10, 20, 12];
    let result = sum(ptr_values);
    if (result != 42) { return 1; }
    return 0;
}
"""


def verify(compiler, root, env):
    file = root / "main.vyx"
    file.write_text(SOURCE, encoding="utf-8")
    (root / "Vyx.toml").write_text(MANIFEST, encoding="utf-8")
    ed = Editor(compiler, root, dict(env, VYX_LSP_WORKERS="1"))
    try:
        ed.open(file)
        uri = ed.source_uri(file)
        assert ed.diagnostics(uri, 1) == []
        def rpc(method, text, marker):
            packet = ed.req(method, {"textDocument": {"uri": uri},
                                      "position": position(text, marker)})
            assert "result" in packet, packet
            return packet["result"]
        hover = rpc("textDocument/hover", SOURCE, "sum(ptr_val")
        assert "*i32" in re.sub(r"\s", "", json.dumps(hover)), hover
        partial = SOURCE.replace("sum(ptr_values)", "sum(ptr_val)")
        ed.change(file, partial)
        items = rpc("textDocument/completion", partial, "sum(ptr_val")
        if isinstance(items, dict):
            items = items["items"]
        ptr = next(item for item in items if item["label"] == "ptr_values")
        assert "*i32" in re.sub(r"\s", "", ptr.get("detail", "")), ptr
        assert ptr["textEdit"]["newText"] == "ptr_values", ptr
        selected = text_edits(partial, [ptr["textEdit"]])
        assert selected == SOURCE, (selected, SOURCE)
        version = ed.change(file, selected)
        assert ed.diagnostics(uri, version) == []
        # position() finds the first occurrence; select the call, not declaration.
        signature = rpc("textDocument/signatureHelp", selected, "let result = sum(")
        assert signature and signature["signatures"], signature
        formal = signature["signatures"][signature["activeSignature"]]["parameters"][0]["label"]
        assert "*i32" in re.sub(r"\s", "", formal), signature
        partial_call = SOURCE.replace("sum(ptr_values)", "su")
        ed.change(file, partial_call)
        items = rpc("textDocument/completion", partial_call, "let result = su")
        if isinstance(items, dict):
            items = items["items"]
        call = next(item for item in items if item["label"] == "sum")
        assert "*i32" in re.sub(r"\s", "", call.get("detail", "")), call
        selected = text_edits(partial_call, [filled(call, {1:"ptr_values", 0:""})])
        assert selected == SOURCE, (selected, SOURCE, call)
        version = ed.change(file, selected)
        assert ed.diagnostics(uri, version) == []
    finally:
        ed.finish()
        ed.close()
    # Cold incomplete document: no history from a successful prior check.
    # The null repair must independently reconstruct genuine scope without
    # changing the partial buffer or writing any synthetic source to disk.
    cold = Editor(compiler, root, dict(env, VYX_LSP_WORKERS="1"))
    try:
        partial = SOURCE.replace("sum(ptr_values)", "sum(ptr_val)")
        cold.open(file, partial)
        uri = cold.source_uri(file)
        rejected = cold.diagnostics(uri, 1)
        assert any("ptr_val" in d["message"] for d in rejected), rejected
        packet = cold.req("textDocument/completion", {"textDocument": {"uri": uri},
                         "position": position(partial, "sum(ptr_val")})
        items = packet["result"]
        if isinstance(items, dict):
            items = items["items"]
        ptr = next(item for item in items if item["label"] == "ptr_values")
        assert "*i32" in re.sub(r"\s", "", ptr.get("detail", "")), ptr
        assert text_edits(partial, [ptr["textEdit"]]) == SOURCE
        assert cold.docs[file.resolve()][0] == partial
        assert file.read_bytes().decode("utf-8").replace("\r\n", "\n") == SOURCE
    finally:
        cold.finish()
        cold.close()
    result = subprocess.run([str(compiler), "run", "--manifest", str(root/"Vyx.toml"),
                             "--target", "app", "-j", "1"], cwd=root, env=env,
                            capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert result.returncode == 0, (result.stdout, result.stderr)
    print("array-pointer LSP diagnostic, hover, variable and call completion/snippet, signature, selected native run PASS")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler", required=True, type=Path)
    p.add_argument("--clang")
    a = p.parse_args()
    env = dict(os.environ)
    if a.clang:
        env["VYX_CLANG"] = a.clang
    with tempfile.TemporaryDirectory(prefix="vyx-array-pointer-lsp-") as tmp:
        verify(a.compiler.resolve(strict=True), Path(tmp), env)


if __name__ == "__main__":
    main()
