"""User's exact Matrix/format/UFCS regression and genuine LSP UFCS probes."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

from lsp_autoimport import Editor, position, text_edits
from lsp_member_completion import filled, detail, names

USER_SOURCE = 'module vyx_application;\nuse std.math;\nstruct MyStruct {\n    field1: i32,\n    field2: f64,\n}\nfn to_string(m:Matrix<f32, 3, 3>) -> String {\n    var result = String::new();\n    for i in 0..3 {\n        for j in 0..3 {\n            result += &format!("{:.2} ", m.data[i][j]);\n        }\n        result += "\\n";\n    }\n    return result;\n}\nfn main() -> i32 {\n    let value = 20;\n    var mat=Matrix<f32, 3, 3>::zeros();\n    mat.data=[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]];\n    var mat2=Matrix<f32, 3, 3>::from([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]]);\n    let m3=mat + mat2;\n    print( "Matrix m3: \\n");\n    print(&m3.to_string());\n    return 0;\n}'
USER_SHA256 = "b1a35db01d38317ca856bfc890c04b74161cf764bcafe5900b53556fe916b02f".replace(" ","")
USER_MANIFEST = """[project]
name="vyx_application"
default="app"
[dependencies]
math="std:math"
[targets.app]
kind="exe"
sources=["main.vyx"]
deps=["math"]
"""
EXPECTED = "Matrix m3: \n2.00 4.00 6.00 \n8.00 10.00 12.00 \n14.00 16.00 18.00 \n"
LIB = """module lib;
derive(Copy)
pub struct Counter { pub number:i32 }
impl Counter {
    pub fn read(&self)->i32 { self.number }
}
pub fn imported(counter:&Counter, by:i32)->i32 { counter.number + by }
pub fn read(counter:&Counter, extra:i32)->i32 { counter.number + extra }
fn hidden(counter:&Counter)->i32 { counter.number }
pub fn wrong(counter:&str)->i32 { str_len(counter) as i32 }
pub struct Grid<T,const N:usize> { pub values:[T;N] }
pub fn pick<T,const N:usize>(grid:&Grid<T,N>, fallback:T)->T { fallback }
pub fn extent<T,const N:usize>(grid:&Grid<T,N>)->usize { N }
pub fn only_three(grid:&Grid<i32,3>)->i32 { grid.values[0] }
pub fn only_two(grid:&Grid<i32,2>)->i32 { grid.values[0] }
pub fn same_shape<T,const N:usize>(grid:&Grid<T,N>, fallback:[T;N])->T { fallback[0] }
"""
OTHER = """module other;
use lib;
pub fn unimported(counter:&Counter)->i32 { counter.number }
"""
APP = """module app;
use lib;
fn inspect(counter:&Counter, bonus:i32)->i32 { counter.number + bonus }
fn increase(counter:&mut Counter, by:i32)->i32 { counter.number=counter.number+by; counter.number }
fn choose(counter:&Counter, by:i32)->i32 { counter.number + by }
fn choose(counter:&Counter, flag:bool)->i32 { if (flag) { counter.number } else { 0 } }
fn choose(counter:&mut Counter, by:i32)->i32 { increase(counter,by) }
fn borrowed<T>(value:&T)->&T { value }
fn no_receiver()->i32 { 7 }
fn irrelevant(value:f64)->f64 { value }
fn by_value(counter:Counter, bonus:i32)->i32 { counter.number+bonus }
fn main()->i32 {
    let fixed=Counter { number:40 };
    var changing=Counter { number:40 };
    let grid=Grid<i32,3> { values:[1,2,3] };
    let shared=&fixed;
    let result=fixed.inspect(2);
    if (result!=42 || fixed.imported(2)!=42 || fixed.read()!=40 || fixed.choose(2)!=42 ||
        fixed.choose(true)!=40 || changing.increase(2)!=42 || grid.pick(42)!=42 ||
        grid.extent()!=3 || grid.only_three()!=1 || grid.same_shape([42,0,0])!=42 || shared.inspect(2)!=42 || fixed.by_value(2)!=42) { return 1; }
    return 0;
}
"""
MANIFEST = """[project]
name="ufcs"
default="app"
[targets.lib]
kind="static"
sources=["lib.vyx"]
[targets.other]
kind="static"
sources=["other.vyx"]
deps=["lib"]
[targets.app]
kind="exe"
sources=["main.vyx"]
deps=["lib"]
"""


def run(compiler, root, env, expected=None):
    result=subprocess.run([str(compiler),"run","--manifest",str(root/"Vyx.toml"),"--target","app","-j","2"],
        cwd=root,env=env,capture_output=True,encoding="utf-8",errors="replace",timeout=120)
    if expected is not None:
        assert result.returncode==0,(result.returncode,result.stdout,result.stderr)
        assert result.stdout==expected,(repr(result.stdout),repr(expected),result.stderr)
    return result


def verify_user(compiler, root, env, baseline):
    root.mkdir()
    raw=USER_SOURCE.encode()
    assert hashlib.sha256(raw).hexdigest()==USER_SHA256
    file=root/"main.vyx"
    file.write_bytes(raw)
    (root/"Vyx.toml").write_text(USER_MANIFEST,encoding="utf-8")
    result=run(compiler,root,env,None if baseline else EXPECTED)
    if baseline:
        assert result.returncode!=0 and "unknown method" in result.stderr and "String.vyx" in result.stderr,(result.stdout,result.stderr)
        print("exact user source negative run reproduced:",result.stderr[-900:],flush=True)
    else:
        print("exact user source output:",repr(result.stdout),flush=True)
    ed=Editor(compiler,root,env)
    try:
        ed.open(file)
        if not baseline:assert ed.diagnostics(ed.source_uri(file),1)==[]
        partial=USER_SOURCE.replace("print(&m3.to_string());","print(&m3.to);")
        ed.change(file,partial)
        reply=ed.req("textDocument/completion",{"textDocument":{"uri":ed.source_uri(file)},
            "position":position(partial,"m3.to")})["result"]
        if isinstance(reply,dict):reply=reply["items"]
        if baseline:
            print("old user m3.to candidates:",[x["label"] for x in reply],flush=True)
            assert not any(item["label"]=="to_string" for item in reply),reply
            return
        item=next(x for x in reply if x["label"]=="to_string")
        assert "String" in detail(item) and item["textEdit"]["newText"]=="to_string()",item
        selected=text_edits(partial,[item["textEdit"]])
        assert selected==USER_SOURCE,(selected,USER_SOURCE)
        version=ed.change(file,selected)
        assert ed.diagnostics(ed.source_uri(file),version)==[]
        # User's initial bytes remain unmodified; the selected snippet
        # recreates exactly the original source with its known SHA.
        assert file.read_bytes()==raw
        assert run(compiler,root,env,EXPECTED).returncode==0
    finally:
        ed.finish()
        ed.close()


def verify_semantic(compiler, root, env, baseline):
    root.mkdir()
    file=root/"main.vyx"
    for name,source in (("main.vyx",APP),("lib.vyx",LIB),("other.vyx",OTHER),("Vyx.toml",MANIFEST)):
        (root/name).write_text(source,encoding="utf-8")
    checked=run(compiler,root,env)
    assert checked.returncode==0,(checked.stdout,checked.stderr)
    ed=Editor(compiler,root,env)
    try:
        ed.open(file)
        assert ed.diagnostics(ed.source_uri(file),1)==[]
        def complete(expr,marker=None):
            text=APP.replace("let result=fixed.inspect(2);","let result="+expr+";")
            ed.change(file,text)
            reply=ed.req("textDocument/completion",{"textDocument":{"uri":ed.source_uri(file)},
                "position":position(text,marker or "let result="+expr)})["result"]
            if isinstance(reply,dict):reply=reply["items"]
            return text,{x["label"]:x for x in reply}
        text,immutable=complete("fixed.")
        if baseline:
            print("old fixed. candidates:",sorted(immutable),flush=True)
            assert not {"inspect","imported","borrowed","choose"}<=set(immutable)
            return
        exclusions=("increase","hidden","wrong","unimported","irrelevant","no_receiver","main","grid","Counter")
        names(immutable,["number","read","inspect","imported","choose","borrowed","by_value"],exclusions)
        assert immutable["read"]["textEdit"]["newText"]=="read()",immutable["read"]
        assert "extra" not in detail(immutable["read"]),immutable["read"]
        assert immutable["inspect"]["kind"] in (2,3),immutable["inspect"]
        assert "i32" in detail(immutable["inspect"]),immutable["inspect"]
        assert "i32" in detail(immutable["imported"]),immutable["imported"]
        _,mutable=complete("changing.")
        names(mutable,["increase","inspect","imported","choose","borrowed"],tuple(x for x in exclusions if x!="increase"))
        _,shared=complete("shared.")
        names(shared,["inspect","imported","choose","borrowed"],exclusions)
        _,generic=complete("grid.")
        names(generic,["pick","extent","borrowed","values","only_three","same_shape"],("only_two","inspect","increase","imported","choose","hidden","unimported","read","wrong","irrelevant","no_receiver"))
        assert "i32" in detail(generic["pick"]),generic["pick"]
        assert "[i32;3]" in detail(generic["values"]),generic["values"]
        assert "[i32;3]" in detail(generic["same_shape"]),generic["same_shape"]
        text,prefix=complete("fixed.ins")
        names(prefix,["inspect"],("imported","read","choose","no_receiver"))
        edit=filled(prefix["inspect"],{1:"2",0:""})
        assert re.sub(r"\s+","",edit["newText"])=="inspect(2)",edit
        selected=text_edits(text,[edit])
        assert selected==APP,(selected,APP)
        version=ed.change(file,selected)
        assert ed.diagnostics(ed.source_uri(file),version)==[]
        assert run(compiler,root,env).returncode==0
        # Generic receiver first parameter is omitted from signature help;
        # remaining arguments use actual concrete types and overloads.
        for call,needed,forbidden in (
            ("fixed.inspect(",["bonus:i32"],["counter:"]),
            ("grid.pick(",["fallback:i32"],["grid:"]),
            ("fixed.choose(",["by:i32","flag:bool"],["counter:"]),
            ("changing.increase(",["by:i32"],["counter:"]),
        ):
            text=APP.replace("let result=fixed.inspect(2);","let result="+call+";")
            ed.change(file,text)
            ans=ed.req("textDocument/signatureHelp",{"textDocument":{"uri":ed.source_uri(file)},
                "position":position(text,"let result="+call)})["result"]
            assert ans and ans["signatures"],(call,ans)
            formal=[re.sub(r"\s+","",p["label"]) for sig in ans["signatures"] for p in sig["parameters"]]
            assert set(needed)<=set(formal),(call,ans)
            assert not any(x in p for x in forbidden for p in formal),(call,ans)
            assert ans.get("activeParameter")==0,(call,ans)
        print("UFCS applicability, borrow, visibility, generic/const, overload, method priority, snippets/signatures and native run PASS",flush=True)
    finally:
        ed.finish()
        ed.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler",type=Path,required=True)
    parser.add_argument("--clang")
    parser.add_argument("--baseline",action="store_true")
    parser.add_argument("--case",choices=["user","semantic"])
    args=parser.parse_args()
    env=dict(os.environ)
    if args.clang:env["VYX_CLANG"]=args.clang
    compiler=args.compiler.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="vyx-ufcs-") as tmp:
        root=Path(tmp)
        if args.case in (None,"user"):verify_user(compiler,root/"user",env,args.baseline)
        if args.case in (None,"semantic"):verify_semantic(compiler,root/"semantic",env,args.baseline)


if __name__=="__main__":
    main()
