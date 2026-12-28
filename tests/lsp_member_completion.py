"""Real stdio LSP member completion of instantiated SDK/user types."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
from lsp import Client
from lsp_autoimport import (position, text_edits, Editor, setup,
    MINIMAL as AUTO_MANIFEST, BASE as AUTO_BASE, MATRIX as AUTO_MATRIX,
    alias_for, manifest_text)
import tomllib

LIB = """module lib;
pub struct Grid<T,const N:usize> { pub values:[T;N], hidden:T }
impl<T,const N:usize> Grid<T,N> {
    pub fn from(values:[T;N], hidden:T)->Self { Self { values: values, hidden: hidden } }
    pub fn first(&self)->&T { &self.values[0] }
    pub fn put(&mut self,v:T)->void { self.values[0]=v; }
    pub fn extent(&self)->usize { N }
    fn secret(&self)->&T { &self.hidden }
}
pub struct Plain { pub value:i32 }
impl Plain {
    pub fn new(value:i32)->Self { Self { value: value } }
    pub fn read(&self)->i32 { self.value }
}
pub struct Wrapper<T,const N:usize> { pub grid:Grid<T,N> }
impl<T,const N:usize> Wrapper<T,N> {
    pub fn from(grid:Grid<T,N>)->Self { Self { grid: grid } }
}
"""
BASE = """module app;
use std.math;
use lib;
fn foo()->Matrix<f32,3,3> { Matrix<f32,3,3>::zeros() }
fn unrelated_global()->i32 { 7 }
fn main()->i32 {
    let mat=Matrix<f32,3,3>{data:[[1,2,3],[4,5,6],[7,8,9]]};
    let m=Matrix<f32,3,3>::zeros();
    var g=Grid<i32,3>::from([1,2,3],9);
    g.put(42);
    if (*g.first()!=42 || g.extent()!=3 || mat.rows()!=3 || *mat.at(0,2)!=3.0f32 || foo().cols()!=3) { return 1; }
    return 0;
}
"""
MANIFEST = """[project]
name="member"
default="app"
[dependencies]
math="std:math"
[targets.lib]
kind="static"
sources=["lib.vyx"]
[targets.app]
kind="exe"
sources=["main.vyx"]
deps=["math","lib"]
"""


class Probe:
    def __init__(self, compiler, root, env):
        self.root = root
        (root / "lib.vyx").write_text(LIB, encoding="utf-8")
        (root / "Vyx.toml").write_text(MANIFEST, encoding="utf-8")
        self.file = root / "main.vyx"
        self.file.write_text(BASE, encoding="utf-8")
        self.uri = self.file.as_uri()
        self.compiler, self.env = compiler, env
        self.client = Client(compiler, root, env)
        self.counter, self.version = 100, 1
        self.text = BASE
        init = self.request("initialize", {"rootUri":root.as_uri(), "capabilities":{
            "textDocument":{"completion":{"completionItem":{"snippetSupport":True,
            "labelDetailsSupport":True}}}}})
        assert init["result"]["capabilities"]["completionProvider"]
        self.client.notify("initialized", {})
        self.client.notify("textDocument/didOpen", {"textDocument":{
            "uri":self.uri,"languageId":"vyx","version":self.version,"text":BASE}})
        assert self.client.diagnostics(self.uri, self.version) == []

    def request(self, method, params=None):
        self.counter += 1
        return self.client.request(self.counter, method, params)

    def change(self, source):
        self.version += 1
        self.text = source
        self.client.notify("textDocument/didChange", {"textDocument":{
            "uri":self.uri,"version":self.version}, "contentChanges":[{"text":source}]})
        return self.client.diagnostics(self.uri,self.version)

    def complete(self, statement, marker, *, source=BASE, trigger="."):
        text = source.replace("    g.put(42);", "    " + statement)
        assert self.change(text), ("expected deliberately incomplete source", text)
        cursor=position(text, marker)
        reply = self.request("textDocument/completion", {"textDocument":{"uri":self.uri},
            "position":cursor, "context":({"triggerKind":2,"triggerCharacter":trigger}
            if marker.endswith(trigger) else {"triggerKind":1})})
        assert "error" not in reply, reply
        items = reply["result"]
        if isinstance(items,dict):items=items["items"]
        assert isinstance(items,list), reply
        return {value["label"]:value for value in items}

    def finish(self):
        if self.client.proc.poll() is None:
            try:
                self.request("shutdown")
                self.client.notify("exit")
                assert self.client.proc.wait(timeout=10)==0
            finally:
                self.client.close()

    def run(self, source):
        self.file.write_text(source,encoding="utf-8")
        result=subprocess.run([str(self.compiler),"run","--manifest",str(self.root/"Vyx.toml"),
            "--target","app","-j","2"],cwd=self.root,env=self.env,capture_output=True,
            encoding="utf-8",errors="replace",timeout=120)
        assert result.returncode==0,(result.returncode,result.stdout,result.stderr)


def names(items, required, forbidden=()):
    keys=set(items)
    assert set(required)<=keys, ("missing members",set(required)-keys,sorted(keys))
    assert not set(forbidden)&keys, ("inapplicable/global members",set(forbidden)&keys,sorted(keys))


def detail(item):
    return re.sub(r"\s+","",item.get("detail","") + " " + str(item.get("labelDetails",{})))


def filled(item, values):
    assert item.get("insertTextFormat")==2, item
    edit=dict(item["textEdit"])
    text=edit["newText"]
    text=re.sub(r"\$\{(\d+)(?::[^}]+)?\}|\$(\d+)",
                lambda match: values.get(int(match.group(1) or match.group(2)),""),text)
    assert "$" not in text,text
    edit["newText"]=text
    return edit


def verify(probe, baseline=False):
    # Exact reported syntax with type+const generic instance and static path.
    instance=probe.complete("let x=mat.;","let x=mat.")
    static=probe.complete("let x=Matrix<f32,3,3>::;","let x=Matrix<f32,3,3>::",trigger=":")
    print("actual Matrix instance labels:",sorted(instance),flush=True)
    print("actual Matrix static labels:",sorted(static),flush=True)
    if baseline:
        assert not {"data","rows","at","matmul"}<=set(instance) or not {"from","zeros"}<=set(static)
        print("legacy missing Matrix instance/static completion reproduced",flush=True)
        return
    common=("unrelated_global","mat","Grid","Matrix","print","foo","g")
    names(instance,["data","rows","cols","at","transpose","matmul","len","index","norm"],
          (*common,"from","zeros","as_raw_mut","at_mut","index_mut","row_mut"))
    names(static,["from","zeros"],(*common,"rows","data","at","matmul","transpose","norm","sin","sin_into"))
    assert instance["data"]["kind"] in (5,10),instance["data"]
    names(instance,["sin","sin_into","exp","log"])
    assert "matrix<f32,3,3>" in detail(instance["data"]),instance["data"]
    assert "&f32" in detail(instance["at"]),instance["at"]
    assert "Matrix<f32,3,K>" in detail(instance["matmul"]),instance["matmul"]
    assert "matrix<f32,3,3>" in detail(static["from"]),static["from"]
    assert "Matrix<f32,3,3>" in detail(static["zeros"]),static["zeros"]
    # Asymmetric extents prove true receiver substitution, not merely
    # reprinting identical square dimensions.
    rectangular=probe.complete("let rect=Matrix<f32,2,3>::zeros(); let x=rect.;",
        "let x=rect.")
    names(rectangular,["data","transpose","matmul"],(*common,"zeros","from"))
    assert "matrix<f32,2,3>" in detail(rectangular["data"]),rectangular["data"]
    assert "Matrix<f32,3,2>" in detail(rectangular["transpose"]),rectangular["transpose"]
    assert "Matrix<f32,3,K>" in detail(rectangular["matmul"]) and "Matrix<f32,2,K>" in detail(rectangular["matmul"]),rectangular["matmul"]
    for key in ("at","matmul"):
        assert instance[key]["kind"] in (2,3),instance[key]
        assert "self" not in instance[key]["textEdit"]["newText"],instance[key]
    # Valid chosen snippets are actually inserted at their original protocol
    # textEdit ranges and compiled/run, not manually invented source.
    chosen=probe.complete("let x=mat.a;","let x=mat.a")
    names(chosen,["at","as_raw"],(*common,"rows","zeros","from"))
    edit=filled(chosen["at"],{1:"0",2:"2",0:""})
    assert edit["newText"]=="at(0, 2)" or edit["newText"]=="at(0,2)",edit
    selected=text_edits(probe.text,[edit]).replace(
        "    if (*g.first()!=42", "    g.put(42);\n    if (*x!=3.0f32 || *g.first()!=42")
    assert probe.change(selected)==[]
    probe.run(selected)
    # Verify static snippet and selected resulting value separately.
    chosen=probe.complete("let x=Matrix<f32,3,3>::ze;","let x=Matrix<f32,3,3>::ze",trigger=":")
    names(chosen,["zeros"],(*common,"from","at"))
    edit=filled(chosen["zeros"],{0:""})
    assert edit["newText"]=="zeros()",edit
    selected=text_edits(probe.text,[edit]).replace("    if (*g.first()!=42",
        "    g.put(42);\n    if (x.rows()!=3 || *g.first()!=42")
    assert probe.change(selected)==[]
    probe.run(selected)
    # Actual generic method snippets: infer K from rhs for matmul, and fill
    # explicit result-only const parameters M,N for reshape.
    multiply=probe.complete("let x=mat.mat;","let x=mat.mat")
    names(multiply,["matmul"],(*common,"from","zeros"))
    edit=filled(multiply["matmul"],{1:"&mat",0:""})
    assert re.sub(r"\s+","",edit["newText"])=="matmul(&mat)",edit
    selected=text_edits(probe.text,[edit]).replace("    if (*g.first()!=42",
        "    g.put(42);\n    if (x.data[0][0]!=30.0f32 || *g.first()!=42")
    assert probe.change(selected)==[]
    probe.run(selected)
    reshape=probe.complete("let x=mat.resh;","let x=mat.resh")
    names(reshape,["reshape"],(*common,"from","zeros"))
    edit=filled(reshape["reshape"],{1:"1",2:"9",0:""})
    assert re.sub(r"\s+","",edit["newText"])=="reshape::<1,9>()",edit
    selected=text_edits(probe.text,[edit]).replace("    if (*g.first()!=42",
        "    g.put(42);\n    if (x.rows()!=1 || x.cols()!=9 || *g.first()!=42")
    assert probe.change(selected)==[]
    probe.run(selected)
    # Receiver type is real expression inference, not identifier lookup.
    for statement,marker,temporary in [
        ("let x=(mat).;","let x=(mat).",True),
        ("let x=foo().;","let x=foo().",True),
        ("let borrowed=&mat; let x=borrowed.;","let x=borrowed.",False),
        ("let x=mat.transpose().;","let x=mat.transpose().",True),
    ]:
        actual=probe.complete(statement,marker)
        names(actual,["at","rows","data"]+(["at_mut"] if temporary else []),
              (*common,"from","zeros",*([] if temporary else ["at_mut"])))
    # Temporary receiver values admit an exclusive receiver when the result
    # borrow is consumed immediately. This is a real language rule, not a
    # weaker test: a shared reference is still forbidden above.
    temporary=BASE.replace("    g.put(42);",
        "    let a=*(mat).at_mut(0,2);\n    let b=*foo().at_mut(0,2);\n"
        "    let c=*mat.transpose().at_mut(0,2);\n    g.put(42);").replace(
        "    if (*g.first()!=42", "    if (a!=3.0f32 || b!=0.0f32 || c!=7.0f32 || *g.first()!=42")
    assert probe.change(temporary)==[]
    probe.run(temporary)
    mutable=probe.complete("let x=mat.;","let x=mat.",source=BASE.replace("let mat=","var mat="))
    names(mutable,["at_mut","as_raw_mut","index_mut","row_mut"],(*common,"from","zeros"))
    # User types need the same generic/const machinery; private members remain
    # inaccessible across modules, and mutable methods require a mutable value.
    user=probe.complete("let x=g.;","let x=g.")
    names(user,["values","first","extent","put"],(*common,"sin","sin_into","hidden","secret","from","rows"))
    assert "[i32;3]" in detail(user["values"]),user["values"]
    assert "&i32" in detail(user["first"]),user["first"]
    assert "i32" in detail(user["put"]),user["put"]
    immutable=probe.complete("let x=g.;","let x=g.",source=BASE.replace("var g=","let g="))
    names(immutable,["values","first","extent"],(*common,"sin","sin_into","put","hidden","secret","from"))
    stat=probe.complete("let x=Grid<i32,3>::;","let x=Grid<i32,3>::",trigger=":")
    names(stat,["from"],(*common,"sin","sin_into","first","extent","put","secret","hidden","values"))
    assert "[i32;3]" in detail(stat["from"]),stat["from"]
    # Non-generic structs are served through the same true type probe.
    plain=probe.complete("let plain=Plain::new(42); let x=plain.;","let x=plain.")
    names(plain,["value","read"],(*common,"sin","sin_into","new","from","put","rows","hidden"))
    assert "i32" in detail(plain["value"]),plain["value"]
    plain_static=probe.complete("let x=Plain::;","let x=Plain::",trigger=":")
    names(plain_static,["new"],(*common,"sin","sin_into","read","value","from","rows"))
    wrapped=probe.complete("let wrapper=Wrapper<i32,3>::from(Grid<i32,3>::from([1,2,3],9)); let x=wrapper.grid.;",
        "let x=wrapper.grid.")
    names(wrapped,["values","first","extent"],(*common,"sin","sin_into","hidden","secret","from","put","grid"))
    assert "[i32;3]" in detail(wrapped["values"]),wrapped["values"]
    assert "&i32" in detail(wrapped["first"]),wrapped["first"]
    # Existing explicit method arguments must be preserved on acceptance.
    existing=probe.complete("let x=mat.resh::<1,9>();","let x=mat.resh")
    names(existing,["reshape"],(*common,"rows","from"))
    edit=existing["reshape"]["textEdit"]
    assert edit["newText"]=="reshape",existing["reshape"]
    selected=text_edits(probe.text,[edit]).replace("    if (*g.first()!=42",
        "    g.put(42);\n    if (x.rows()!=1 || x.cols()!=9 || *g.first()!=42")
    assert probe.change(selected)==[]
    probe.run(selected)
    # Prefix completion with an existing argument list must not double-insert.
    partial=probe.complete("let x=mat.a(0,2);","let x=mat.a")
    names(partial,["at"],(*common,"rows","zeros"))
    assert "(" not in partial["at"]["textEdit"]["newText"],partial["at"]
    # Cold, already-incomplete document must still resolve actual members.
    cold=BASE.replace("    g.put(42);","    let x=mat.;")
    probe.client.notify("textDocument/didClose",{"textDocument":{"uri":probe.uri}})
    probe.version += 1
    probe.text=cold
    probe.client.notify("textDocument/didOpen",{"textDocument":{
        "uri":probe.uri,"languageId":"vyx","version":probe.version,"text":cold}})
    assert probe.client.diagnostics(probe.uri,probe.version)
    raw=probe.request("textDocument/completion",{"textDocument":{"uri":probe.uri},
        "position":position(cold,"let x=mat.")})["result"]
    if isinstance(raw,dict):raw=raw["items"]
    names({i["label"]:i for i in raw},["data","at","matmul"],(*common,"from","zeros"))
    # New document state with no prior valid receiver snapshot.
    fresh=BASE.replace("    g.put(42);","    let x=unknown.;")
    assert probe.change(fresh)
    res=probe.request("textDocument/completion",{"textDocument":{"uri":probe.uri},
        "position":position(fresh,"unknown.")})["result"]
    if isinstance(res,dict):res=res["items"]
    assert not res,res
    # Real signatureHelp must omit self from formal parameter labels and
    # distinguish the active argument in both instance and static calls.
    for call,active,formal,returned in [
        ("mat.at(",0,["i:usize","j:usize"],"&f32"),
        ("mat.at(0, ",1,["i:usize","j:usize"],"&f32"),
        ("Matrix<f32,3,3>::from(",0,["data:matrix<f32,3,3>"],"Matrix<f32,3,3>"),
        ("mat.reshape::<1,9>(",None,[],"Matrix<f32,1,9>"),
    ]:
        text=BASE.replace("    g.put(42);","    let x="+call+";")
        assert probe.change(text)
        reply=probe.request("textDocument/signatureHelp",{"textDocument":{"uri":probe.uri},
            "position":position(text,"let x="+call)})["result"]
        assert reply and reply["signatures"],(call,reply)
        signature=reply["signatures"][reply.get("activeSignature",0)]
        normalize=lambda x:re.sub(r"\s+","",x)
        assert [normalize(p["label"]) for p in signature["parameters"]]==formal,(call,reply)
        assert normalize(signature["label"]).endswith("->"+returned),(call,reply)
        if active is not None:assert reply.get("activeParameter")==active,(call,reply)
    print("instantiated members, visibility, mutability, nested/borrowed/static, prefixes/snippets and native runs PASS",flush=True)


def verify_autoimport_members(compiler, root, env):
    # Single real editor session: start with zero SDK dependencies, accept a
    # user's explicit use, apply WorkspaceEdit, then resolve concrete member
    # candidates without reopening or recreating the LSP process.
    source=setup(root,AUTO_MANIFEST,AUTO_BASE)
    manifest=root/"Vyx.toml"
    ed=Editor(compiler,root,env)
    try:
        ed.open(source)
        assert ed.diagnostics(ed.source_uri(source),1)==[]
        assert "dependencies" not in tomllib.loads(manifest_text(manifest))
        edited=AUTO_BASE.replace("module app;","module app;\nuse std.math;")
        ed.change(source,edited)
        ed.request_count(1)
        doc=tomllib.loads(manifest_text(manifest))
        assert doc["targets"]["app"]["deps"]==[alias_for(doc,"std:math")]
        partial=AUTO_MATRIX.replace("let c = a.matmul(&b);","let c = a.;")
        ed.change(source,partial)
        member=ed.complete(source,"let c = a.","matmul")
        assert member["kind"]==2 and "Matrix<f64,2,K>" in detail(member),member
        assert "(" in member["textEdit"]["newText"],member
        partial=AUTO_MATRIX.replace("let c = a.matmul(&b);","let c = Matrix<f64,2,2>::;")
        ed.change(source,partial)
        static=ed.complete(source,"let c = Matrix<f64,2,2>::","zeros")
        assert static["kind"]==2 and "Matrix<f64,2,2>" in detail(static),static
        assert static["textEdit"]["newText"]=="zeros()",static
        version=ed.change(source,AUTO_MATRIX)
        assert ed.diagnostics(ed.source_uri(source),version)==[]
        ed.no_new_requests(1)
        ed.save(source)
        result=subprocess.run([str(compiler),"run","--manifest",str(manifest),"--target","app","-j","2"],
            cwd=root,env=env,capture_output=True,encoding="utf-8",errors="replace",timeout=120)
        assert result.returncode==0,(result.returncode,result.stdout,result.stderr)
        ed.finish()
    finally:
        ed.close()
    print("single LSP session: initially missing SDK dep -> explicit import workspace edit -> concrete instance/static completion -> native matrix run PASS",flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler",type=Path,required=True)
    p.add_argument("--clang")
    p.add_argument("--baseline",action="store_true")
    p.add_argument("--combined-only",action="store_true")
    args=p.parse_args()
    env=dict(os.environ)
    if args.clang:env["VYX_CLANG"]=args.clang
    compiler=args.compiler.resolve(strict=True)
    if not args.combined_only:
        with tempfile.TemporaryDirectory(prefix="vyx-member-completion-") as tmp:
            probe=Probe(compiler,Path(tmp),env)
            try:verify(probe,args.baseline)
            finally:probe.finish()
    if not args.baseline:
        with tempfile.TemporaryDirectory(prefix="vyx-member-autoimport-") as tmp:
            verify_autoimport_members(compiler,Path(tmp),env)


if __name__=="__main__":
    main()
