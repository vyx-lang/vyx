"""Real LSP completion and signature integration, including incomplete code and URI escaping."""
import argparse
import os
from pathlib import Path
import tempfile
from lsp import Client


def verify(compiler, cwd, env, snippets):
    src = cwd / "main.vyx"
    initial = "module demo;\nstruct MyStruct { field1: i32, field2: f64 }\nfn test(a: i32, b: i32)->i32 { return a+b; }\nfn main()->i32 { let x = test(1, 2); return x; }\n"
    src.write_text(initial, encoding="utf-8")
    (cwd / "Vyx.toml").write_text('[project]\nname="demo"\ndefault="app"\n[targets.app]\nsources=["main.vyx"]\n', encoding="utf-8")
    c = Client(compiler, cwd, env)
    uri = src.as_uri()
    if os.name == "nt":
        # pathlib supplies file:///E:/..., preserve client-style encoded drive colon.
        import re
        uri = re.sub(r"^(file:///)([A-Za-z]):/", r"\1\2%3A/", src.as_uri())
    init = c.request(1, "initialize", {"rootUri": cwd.as_uri(), "capabilities": {"textDocument": {"completion": {"completionItem": {"snippetSupport": snippets}}}}})
    assert init["result"]["capabilities"]["signatureHelpProvider"]
    c.notify("initialized", {})
    c.notify("textDocument/didOpen", {"textDocument": {"uri": uri, "languageId": "vyx", "version": 1, "text": initial}})
    try:
        assert c.diagnostics(uri, 1) == []
        v = 1
        def change(text):
            nonlocal v
            v += 1
            c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": v}, "contentChanges": [{"text": text}]})
        def ask(text, marker, method="textDocument/completion"):
            offset = text.index(marker) + len(marker)
            line = text[:offset].count("\n")
            col = len(text[:offset].rsplit("\n", 1)[-1])
            result = c.request(v+100, method, {"textDocument": {"uri": uri}, "position": {"line": line, "character": col}})
            assert "error" not in result, result
            return result["result"]
        def item(text, marker, name):
            result = ask(text, marker)
            if isinstance(result, dict): result = result["items"]
            return next(x for x in result if x["label"] == name)
        partial = initial.replace("test(1, 2)", "MyS")
        change(partial)
        got = item(partial, "= MyS", "MyStruct")
        assert got["kind"] == 22
        if snippets: assert "field1:" in got["insertText"] and "field2:" in got["insertText"]
        partial = initial.replace("test(1, 2)", "te")
        change(partial)
        got = item(partial, "= te", "test")
        assert "(" in got["insertText"] and "a: i32" in got["detail"], got
        assert ("${1:a}" in got["insertText"]) == snippets, got
        assert got["filterText"] == "test" and got["labelDetails"]["detail"].startswith("(a: i32"), got
        assert got["textEdit"]["newText"] == got["insertText"] and got["textEdit"]["range"]["end"]["character"] - got["textEdit"]["range"]["start"]["character"] == 2, got
        change(initial)
        signature = ask(initial, "test(1, ", "textDocument/signatureHelp")
        assert signature["activeParameter"] == 1 and len(signature["signatures"][0]["parameters"]) == 2, signature
        partial_call = initial.replace("test(1, 2)", "test(1, ")
        change(partial_call)
        signature = ask(partial_call, "test(1, ", "textDocument/signatureHelp")
        assert signature["activeParameter"] == 1, signature
        overloaded = initial.replace("fn main()", "fn over(a:i32)->i32 {return a;}\nfn over(a:i32,b:i32)->i32 {return a+b;}\nfn main()").replace("test(1, 2)", "over(1, 2)")
        change(overloaded)
        assert c.diagnostics(uri,v) == []
        signature = ask(overloaded, "over(1, ", "textDocument/signatureHelp")
        assert len(signature["signatures"]) == 2 and signature["activeParameter"] == 1, signature
        assert len(signature["signatures"][signature["activeSignature"]]["parameters"]) == 2, signature
        partial_overload = overloaded.replace("over(1, 2)", "over(1, ")
        change(partial_overload)
        signature = ask(partial_overload, "over(1, ", "textDocument/signatureHelp")
        assert len(signature["signatures"]) == 2 and len(signature["signatures"][signature["activeSignature"]]["parameters"]) == 2, signature
        builtin_text=initial.replace("let x = test(1, 2);", "pri; let x = 0;")
        change(builtin_text)
        got=item(builtin_text,"{ pri","print")
        assert got["insertText"] == ("print(${1:value})" if snippets else "print()"), got
        complete_print=initial.replace("let x = test(1, 2);", 'print("hi"); let x = 0;')
        change(complete_print)
        assert c.diagnostics(uri,v)==[]
        signature=ask(complete_print,"print(", "textDocument/signatureHelp")
        assert signature["signatures"][0]["parameters"][0]["label"]=="value: &str",signature
        partial = initial.replace("module demo;", "module demo;\nuse std.i")
        change(partial)
        got = item(partial, "use std.i", "std.io")
        assert got["textEdit"]["newText"] == "std.io" and "target deps" in got["detail"], got
        assert src.read_text(encoding="utf-8") == initial
        c.request(900, "shutdown")
        c.notify("exit")
        assert c.proc.wait(timeout=10) == 0
    finally:
        c.close()


def verify_qualified(compiler, cwd, env):
    app, dep = cwd / "app.vyx", cwd / "dep.vyx"
    dep.write_text("module dep;\npub struct Public { pub x:i32 }\nstruct Private { x:i32 }\npub fn exported(a:i32)->i32 {return a;}\nfn hidden()->i32 {return 0;}\n", encoding="utf-8")
    text = "module app;\nuse dep;\nfn main()->i32 { let x=dep.Pu; return 0; }\n"
    app.write_text(text, encoding="utf-8")
    (cwd / "Vyx.toml").write_text('[project]\nname="app"\ndefault="app"\n[targets.dep]\nkind="static"\nsources=["dep.vyx"]\n[targets.app]\nsources=["app.vyx"]\ndeps=["dep"]\n', encoding="utf-8")
    c = Client(compiler, cwd, env); uri = app.as_uri()
    try:
        c.request(1, "initialize", {"rootUri": cwd.as_uri(), "capabilities": {"textDocument": {"completion": {"completionItem": {"snippetSupport": True}}}}})
        c.notify("initialized", {})
        c.notify("textDocument/didOpen", {"textDocument": {"uri": uri, "languageId": "vyx", "version": 1, "text": text}})
        assert c.diagnostics(uri, 1)
        for v, suffix, expected in [(2,"Pu",{"Public"}), (3,"ex",{"exported"}), (4,"",{"Public","exported"})]:
            edited = text.replace("dep.Pu", "dep." + suffix)
            c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": v}, "contentChanges": [{"text": edited}]})
            result = c.request(v+100, "textDocument/completion", {"textDocument": {"uri": uri}, "position": {"line": 2, "character": edited.splitlines()[2].index("dep.")+4+len(suffix)}})["result"]
            items = {x["label"]:x for x in result}
            assert set(items) == expected, items
            if "exported" in items:
                assert items["exported"]["insertText"] == "exported(${1:a})", items
        c.request(900, "shutdown"); c.notify("exit")
        assert c.proc.wait(timeout=10) == 0
    finally:
        c.close()


def verify_user_partial(compiler,cwd,env,prior_valid):
    # Exact reported editor state: no space around '=', incomplete
    # initializer and no semicolon, diagnostic My unknown at 14:10.
    base = ("module vyx_application;\nfn test() -> i32 {\n    let value = 10;\n"
            "    print(\"Hello, Vyx!\\n\");\n    return 0;\n}\n"
            "struct MyStruct {\n    field1: i32,\n    field2: f64,\n}\n"
            "fn main() -> i32 {\n    let value = 20;\n    print(\"Hello, Vyx!\\n\");\n"
            "    test();\n    let a=\n    return 0;\n}\n")
    saved=base.replace("let a=","let a=MyStruct{field1:5, field2:3.14};")
    source=cwd/"main.vyx";source.write_text(saved,encoding="utf-8")
    (cwd/"Vyx.toml").write_text('[project]\nname="exact_my"\ndefault="app"\n[targets.app]\nsources=["main.vyx"]\n',encoding="utf-8")
    uri=source.as_uri()
    if os.name=="nt":
        import re
        uri=re.sub(r"^(file:///)([A-Za-z]):",lambda m:m.group(1)+m.group(2).lower()+"%3A",uri)
    c=Client(compiler,cwd,env)
    try:
        c.request(1,"initialize",{"rootUri":cwd.as_uri(),"capabilities":{"textDocument":{"completion":{"completionItem":{"snippetSupport":True,"labelDetailsSupport":True}}}}})
        c.notify("initialized",{})
        c.notify("textDocument/didOpen",{"textDocument":{"uri":uri,"languageId":"vyx","version":1,"text":saved if prior_valid else base}})
        opening=c.diagnostics(uri,1)
        if prior_valid: assert opening==[]
        v=1
        if prior_valid:
            v+=1;c.notify("textDocument/didChange",{"textDocument":{"uri":uri,"version":v},"contentChanges":[{"text":base}]});assert c.diagnostics(uri,v)
        for i,char in enumerate("My"):
            v+=1;col=10+i
            c.notify("textDocument/didChange",{"textDocument":{"uri":uri,"version":v},"contentChanges":[{"range":{"start":{"line":14,"character":col},"end":{"line":14,"character":col}},"text":char}]})
            diagnostic=c.diagnostics(uri,v)
            assert any(x["code"]=="E0203" and x["message"]=="unknown value '"+("My"[:i+1])+"'" for x in diagnostic),diagnostic
            result=c.request(v+100,"textDocument/completion",{"textDocument":{"uri":uri},"position":{"line":14,"character":col+1},"context":{"triggerKind":1}})["result"]
            items=result["items"] if isinstance(result,dict) else result
            assert len(items)==1 and items[0]["label"]=="MyStruct" and items[0]["kind"]==22,items
            got=items[0]
            assert got["insertTextFormat"]==2 and got["textEdit"]["range"]=={"start":{"line":14,"character":10},"end":{"line":14,"character":col+1}},got
            assert "field1: " in got["textEdit"]["newText"] and "field2: " in got["textEdit"]["newText"],got
        c.request(900,"shutdown");c.notify("exit");assert c.proc.wait(timeout=10)==0
        assert source.read_text(encoding="utf-8")==saved
    finally:c.close()


def verify_sdk_matrix(compiler,cwd,env,declared):
    source=cwd/"main.vyx"
    valid=("module matrix_app;\nuse std.math;\nfn main()->i32 {\n"
           "    let a = Matrix<f64,2,2>::from([[1,2],[3,4]]);\n"
           "    let b = Matrix<f64,2,2>::zeros();\n"
           "    let c = a.matmul(&b);\n"
           "    if(c.rows()!=2 || c.cols()!=2 || *c.at(0,1)!=0.0){ return 1; }\n"
           "    0\n}\n")
    text=valid if declared else ("module matrix_app;\nuse std.math;\nuse std.numerics;\n"
          "fn main()->i32 {\n    let mat=Ma\n    0\n}\n")
    source.write_text(text,encoding="utf-8")
    manifest='[project]\nname="matrix_app"\ndefault="app"\n'
    if declared:manifest+='[dependencies]\nm="std:math"\n'
    manifest+='[targets.app]\nkind="exe"\nsources=["main.vyx"]\n'
    if declared:manifest+='deps=["m"]\n'
    (cwd/"Vyx.toml").write_text(manifest,encoding="utf-8")
    uri=source.as_uri();c=Client(compiler,cwd,env)
    try:
        c.request(1,"initialize",{"rootUri":cwd.as_uri(),"capabilities":{"textDocument":{"completion":{"completionItem":{"snippetSupport":True}}}}})
        c.notify("initialized",{})
        c.notify("textDocument/didOpen",{"textDocument":{"uri":uri,"languageId":"vyx","version":1,"text":text}})
        diag=c.diagnostics(uri,1)
        if declared:
            assert not diag,diag
            edited=valid.replace("let a = Matrix<f64,2,2>::from([[1,2],[3,4]]);","let a = Ma;")
            c.notify("textDocument/didChange",{"textDocument":{"uri":uri,"version":2},"contentChanges":[{"text":edited}]})
            line=3;col=14
        else:
            deps=[d for d in diag if d.get("code")=="VYXSDK001"]
            assert len(deps)==2 and any("std:math" in d["message"] for d in deps) and any("std:numerics" in d["message"] for d in deps),diag
            line=4;col=14
        result=c.request(20,"textDocument/completion",{"textDocument":{"uri":uri},"position":{"line":line,"character":col}})["result"]
        items=result.get("items",[]) if isinstance(result,dict) else result
        matrix=next(x for x in items if x["label"]=="Matrix")
        assert matrix["kind"]==22 and "std:math" in matrix["detail"],matrix
        assert ("requires Vyx.toml" in matrix["detail"])!=declared,matrix
        assert "<" in matrix["textEdit"]["newText"] and "data:" in matrix["textEdit"]["newText"],matrix
        assert matrix["textEdit"]["range"]=={"start":{"line":line,"character":col-2},"end":{"line":line,"character":col}},matrix
        assert not any(x["label"]=="Matrix" and x is not matrix for x in items)
        # Public math re-export must be resolved to the actual SDK function,
        # never guessed from a name or leaked from a private nested declaration.
        part=("module matrix_app;\nuse std.math;\nfn main()->i32 {\n    let x=si\n    0\n}\n")
        c.notify("textDocument/didChange",{"textDocument":{"uri":uri,"version":3},"contentChanges":[{"text":part}]})
        r=c.request(21,"textDocument/completion",{"textDocument":{"uri":uri},"position":{"line":3,"character":12}})["result"]
        values=r["items"] if isinstance(r,dict) else r
        sin=next(x for x in values if x["label"]=="sin")
        assert sin["kind"]==3 and "sin(" in sin["textEdit"]["newText"],sin
        assert source.read_text(encoding="utf-8")==text
        c.request(900,"shutdown");c.notify("exit");assert c.proc.wait(timeout=10)==0
    finally:c.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--compiler", type=Path, required=True); p.add_argument("--clang")
    a = p.parse_args(); env = os.environ.copy()
    if a.clang: env["VYX_CLANG"] = a.clang
    for snippets in (False, True):
        with tempfile.TemporaryDirectory(prefix="vyx-completion-") as tmp:
            verify(a.compiler.resolve(), Path(tmp), env, snippets)
    with tempfile.TemporaryDirectory(prefix="vyx-qualified-") as tmp:
        verify_qualified(a.compiler.resolve(), Path(tmp), env)
    for prior in (False,True):
        with tempfile.TemporaryDirectory(prefix="vyx-exact-my-") as tmp:
            verify_user_partial(a.compiler.resolve(),Path(tmp),env,prior)
    for declared in (False,True):
        with tempfile.TemporaryDirectory(prefix="vyx-sdk-matrix-") as tmp:
            verify_sdk_matrix(a.compiler.resolve(),Path(tmp),env,declared)
    print("LSP completion: SDK Matrix and re-exports, exact no-whitespace M->My, structs, constructor snippets, call snippets and overload signature selection, real stdlib import, percent URI passed")
