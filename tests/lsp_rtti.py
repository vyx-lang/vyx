"""Actual stdio LSP: compile-time type descriptors and std.any methods."""
import argparse
import os
from pathlib import Path
import tempfile
from lsp import Client

HERE=Path(__file__).resolve().parent
BASE='''module editor_rtti;
use std.any;
use std.reflect;
struct Probe { @[reflect] pub value:i32 }
fn main()->i32 {
    let source = 42i32;
    let info = typeof(source);
    let boxed = source as Any;
    let table = indexedFields::<Probe>();
    let count = info.typeSize;
    let restored = boxed as i32;
    return restored;
}
'''
MANIFEST='''[project]
name="editor_rtti"
default="app"
[dependencies]
any="std:any"
std="std:std"
[targets.app]
kind="exe"
sources=["main.vyx"]
deps=["any","std"]
'''
PROPERTIES={"typeName","typeid","abiName","typeSize","alignSize","bitsSize"}


def verify(compiler, root, env):
    (root/"Vyx.toml").write_text(MANIFEST,encoding="utf-8")
    file=root/"main.vyx";file.write_text(BASE,encoding="utf-8");uri=file.as_uri()
    client=Client(str(compiler),root,env);counter=0;version=1
    def request(method,params=None):
        nonlocal counter
        counter+=1;return client.request(counter,method,params)
    def completion(text,anchor,trigger=None):
        nonlocal version
        version+=1;client.notify("textDocument/didChange",{"textDocument":{"uri":uri,"version":version},"contentChanges":[{"text":text}]})
        client.diagnostics(uri,version)
        n=text.index(anchor)+len(anchor);before=text[:n];line=before.count("\n");column=len(before.rsplit("\n",1)[-1].encode("utf-16-le"))//2
        context={"triggerKind":2,"triggerCharacter":trigger} if trigger else {"triggerKind":1}
        msg=request("textDocument/completion",{"textDocument":{"uri":uri},"position":{"line":line,"character":column},"context":context})
        assert "error" not in msg,msg
        items=msg["result"];items=items["items"] if isinstance(items,dict) else items
        return {item["label"]:item for item in items}
    try:
        init=request("initialize",{"rootUri":root.as_uri(),"capabilities":{"textDocument":{"completion":{"completionItem":{"snippetSupport":True,"labelDetailsSupport":True}},"semanticTokens":{"requests":{"full":True},"tokenTypes":[],"tokenModifiers":[],"formats":["relative"]}}}})
        assert init["result"]["capabilities"]["completionProvider"],init
        legend=init["result"]["capabilities"]["semanticTokensProvider"]["legend"]
        client.notify("initialized",{});client.notify("textDocument/didOpen",{"textDocument":{"uri":uri,"languageId":"vyx","version":version,"text":BASE}})
        diagnostics=client.diagnostics(uri,version);assert diagnostics==[],diagnostics
        tokens=request("textDocument/semanticTokens/full",{"textDocument":{"uri":uri}})["result"]["data"]
        found=False;line=column=0;lines=BASE.splitlines()
        for i in range(0,len(tokens),5):
            dl,dc,length,kind,mods=tokens[i:i+5];line+=dl;column=(column+dc) if dl==0 else dc
            word=lines[line][column:column+length]
            if word=="typeof":
                assert legend["tokenTypes"][kind]=="function",(word,kind,legend)
                assert mods & (1<<legend["tokenModifiers"].index("defaultLibrary")),(word,mods)
                found=True
        assert found,"typeof not highlighted as a builtin function"
        items=completion(BASE.replace("info.typeSize;","info.;"),"info.",".")
        assert PROPERTIES<=set(items),(PROPERTIES-set(items),items)
        for field in PROPERTIES:
            item=items[field];assert item["kind"]==5 and "read-only" in item["detail"],item
            assert "(" not in item.get("insertText",item["label"]),item
        partial=completion(BASE.replace("info.typeSize;","typeof::<i32>().ty;"),"typeof::<i32>().ty")
        assert {"typeName","typeid","typeSize"}<=set(partial),partial
        assert not {"abiName","alignSize","bitsSize"}&set(partial),partial
        builtins=completion(BASE.replace("typeof(source);","typ;"),"= typ")
        assert {"typeof","typeid"}<=set(builtins),builtins
        assert "::<${1:T}>()" in builtins["typeof"].get("insertText",""),builtins["typeof"]
        methods=completion(BASE.replace("info.typeSize;","boxed.;"),"boxed.",".")
        assert {"is","get","try_into","into","type_name"}<=set(methods),methods
        assert "get_mut" not in methods,methods
        mutable=completion(BASE.replace("let boxed","var boxed").replace("info.typeSize;","boxed.;"),"boxed.",".")
        assert "get_mut" in mutable and "get::<" in mutable["get"]["insertText"],mutable
        indexed=completion(BASE.replace("info.typeSize;","table.;"),"table.",".")
        assert {"find","at","count","iter"}<=set(indexed),indexed
        assert not {"members","buckets","bucket_count"}&set(indexed),indexed
        index_factory=completion(BASE.replace("indexedFields::<Probe>();","indexedF;"),"= indexedF")
        assert "indexedFields" in index_factory,index_factory
        print("Real LSP RTTI six readonly fields, generic/partial completion, builtin snippet/highlight, Any and IndexedMembers methods PASS",flush=True)
    finally:
        if client.proc.poll() is None:
            try:
                request("shutdown");client.notify("exit");assert client.proc.wait(timeout=10)==0
            finally:client.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--compiler",type=Path,required=True);parser.add_argument("--clang");args=parser.parse_args()
    env=dict(os.environ,VYX_LSP_WORKERS="1",VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1");env.setdefault("VYX_STDLIB",str(HERE.parent/"stdlib"))
    if args.clang:env["VYX_CLANG"]=args.clang
    with tempfile.TemporaryDirectory(prefix="vyx-rtti-lsp-") as tmp:verify(args.compiler.resolve(),Path(tmp),env)
