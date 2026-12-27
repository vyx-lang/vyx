"""Real file URI aliases: disk identity, overlays and validated rename."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from lsp import Client


def new_client(compiler, root, folders, env):
    c=Client(compiler,root,env)
    reply=c.request(1,"initialize",{"processId":None,"rootUri":folders[0].as_uri(),
        "workspaceFolders":[{"uri":x.as_uri(),"name":x.name} for x in folders],
        "capabilities":{"workspace":{"workspaceEdit":{"documentChanges":True}}}})
    assert "result" in reply,reply
    c.notify("initialized",{})
    return c


def finish(c):
    assert c.request(99,"shutdown")["result"] is None
    c.notify("exit")
    assert c.proc.wait(timeout=10)==0


def verify(compiler,actual,presented,env):
    dep=actual/"dep.vyx"; main=actual/"main.vyx"; other=actual/"other.vyx"
    dep_text="module dep;\npub fn alias_answer()->i32{return 42;}\n"
    main_text="module app;\nuse dep;\nfn main()->i32{return dep.alias_answer();}\n"
    other_text="module other;\nuse dep;\npub fn value()->i32{return dep.alias_answer();}\n"
    for path,text in ((dep,dep_text),(main,main_text),(other,other_text)):path.write_text(text,encoding="utf-8")
    (actual/"Vyx.toml").write_text('''[project]
name="workspace_alias"
default="app"
[targets.dep]
kind="static"
sources=["dep.vyx"]
[targets.app]
sources=["main.vyx"]
deps=["dep"]
[targets.other]
kind="static"
sources=["other.vyx"]
deps=["dep"]
''',encoding="utf-8")
    shown_dep=(presented/"dep.vyx").as_uri();shown_main=(presented/"main.vyx").as_uri();shown_other=(presented/"other.vyx").as_uri()
    real_dep=dep.as_uri()
    assert shown_dep!=real_dep
    c=new_client(compiler,actual,[presented,actual],env)
    ident={"uri":shown_main}
    pos={"line":2,"character":main_text.splitlines()[2].index("alias_answer")}
    def ask(i,method,**kw):return c.request(i,method,{"textDocument":ident,"position":pos,**kw})
    def symbols(i,uri,line=1):
        rows=c.request(i,"workspace/symbol",{"query":"alias_answer"})["result"]
        assert len(rows)==1 and rows[0]["location"]["uri"]==uri and rows[0]["location"]["range"]["start"]["line"]==line,rows
    def definition(i,uri,line=1):
        reply=ask(i,"textDocument/definition");assert "result" in reply,reply
        assert reply["result"]["uri"]==uri and reply["result"]["range"]["start"]=={"line":line,"character":7},reply
    def references(i,uri):
        reply=ask(i,"textDocument/references",context={"includeDeclaration":True});assert "result" in reply,reply
        assert len(reply["result"])==3 and {x["uri"] for x in reply["result"]}=={uri,shown_main,shown_other},reply
    def rename(i,uri,version):
        reply=ask(i,"textDocument/rename",newName="alias_deliver");assert "result" in reply,reply
        edits=reply["result"]["documentChanges"]
        versions={e["textDocument"]["uri"]:e["textDocument"]["version"] for e in edits}
        assert versions=={uri:version,shown_main:1,shown_other:None} and all(len(e["edits"])==1 for e in edits),edits
    try:
        symbols(2,shown_dep)
        stats=c.request(3,"vyx/workspaceIndexStats",{})["result"]
        assert stats["diskFiles"]==3 and stats["diskFunctions"]==3,stats
        c.notify("textDocument/didOpen",{"textDocument":{**ident,"languageId":"vyx","version":1,"text":main_text}})
        assert c.diagnostics(shown_main,1)==[]
        definition(4,shown_dep);references(5,shown_dep);rename(6,shown_dep,None)
        overlay="// editor-only alias overlay\n"+dep_text+"pub fn alias_overlay()->i32{return 7;}\n"
        c.notify("textDocument/didOpen",{"textDocument":{"uri":real_dep,"languageId":"vyx","version":7,"text":overlay}})
        assert c.diagnostics(real_dep,7)==[]
        assert c.diagnostics(shown_main,1)==[]
        symbols(7,real_dep,2);definition(8,real_dep,2);references(9,real_dep);rename(10,real_dep,7)
        extra=c.request(11,"workspace/symbol",{"query":"alias_overlay"})["result"]
        assert len(extra)==1 and extra[0]["location"]["uri"]==real_dep,extra
        c.notify("textDocument/didClose",{"textDocument":{"uri":real_dep}})
        assert c.diagnostics(real_dep)==[]
        symbols(12,shown_dep);definition(13,shown_dep)
        assert c.request(14,"workspace/symbol",{"query":"alias_overlay"})["result"]==[]
        finish(c)
    finally:c.close()
    # The same persisted catalog is used by a different client spelling;
    # previous presentation aliases must never leak into the returned URI.
    c=new_client(compiler,actual,[actual],env)
    try:
        rows=c.request(2,"workspace/symbol",{"query":"alias_answer"})["result"]
        assert len(rows)==1 and rows[0]["location"]["uri"]==real_dep,rows
        finish(c)
    finally:c.close()
    assert dep.read_text()==dep_text and main.read_text()==main_text and other.read_text()==other_text
    print("workspace alias: one physical catalog, client URI presentation, mixed alias overlays, exact refs/versioned rename/restart and unchanged sources PASS")


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--compiler",type=Path,required=True)
    a=p.parse_args();env=os.environ.copy()
    with tempfile.TemporaryDirectory(prefix="vyx-alias-") as tmp:
        root=Path(tmp).resolve();actual=root/"physical";actual.mkdir();alias=root/"workspace alias"
        try:alias.symlink_to(actual,target_is_directory=True)
        except OSError:
            if os.name!="nt":raise
            result=subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(alias),str(actual)],capture_output=True)
            assert result.returncode==0 and alias.is_dir(),(result.stdout,result.stderr)
        try:verify(a.compiler.resolve(),actual,alias,env)
        finally:
            if alias.is_symlink():alias.unlink()
            else:alias.rmdir()
