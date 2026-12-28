"""Real LSP 3.17 semanticTokens full/range with UTF-16 source coordinates."""
import argparse, os, tempfile, json, subprocess
from pathlib import Path
from lsp import Client

SOURCE = """module demo;
struct MyStruct {
    field1: i32,
    field2: f64,
}
fn test(param: i32) -> i32 {
    let local = param;
    var mutable = local;
    mutable += 1;
    return mutable;
}
fn main() -> i32 {
    let s: MyStruct = MyStruct { field1: 1, field2: 2.5 };
    print("中文😀"); let value = s.field1;
    return test(value);
}
"""

def utf16(s):
    return len(s.encode("utf-16-le"))//2

def decode(source, data, legend):
    assert len(data)%5 == 0, data
    lines=source.splitlines(); line=column=0; rows=[]
    last=None
    for i in range(0,len(data),5):
        dl,dc,length,kind,mask=data[i:i+5]
        assert all(isinstance(v,int) and v>=0 for v in (dl,dc,length,kind,mask))
        line+=dl; column=column+dc if dl==0 else dc
        assert line<len(lines) and length>0 and column+length<=utf16(lines[line]), (line,column,length)
        if last and line==last[0]: assert column>=last[1]+last[2], (last,(line,column,length))
        encoded=lines[line].encode("utf-16-le")
        name=encoded[2*column:2*(column+length)].decode("utf-16-le")
        modifiers={x for bit,x in enumerate(legend["tokenModifiers"]) if mask&(1<<bit)}
        rows.append((line,column,length,name,legend["tokenTypes"][kind],modifiers))
        last=(line,column,length)
    return rows

def check(rows,name,kind,line=None,modifier=None):
    found=[r for r in rows if r[3]==name and r[4]==kind and (line is None or r[0]==line) and (modifier is None or modifier in r[5])]
    assert found, (name,kind,line,modifier,[(r[0],r[3],r[4],r[5]) for r in rows])

def verify(compiler, env, root):
    path=root/"highlight.vyx"; path.write_text(SOURCE,encoding="utf-8")
    # Verify the compiler/worker compact internal transport, not a synthetic
    # token stream: path dictionary, unique location identities and real spans.
    output=subprocess.run([str(compiler),str(path),"--emit=lsp-index","--jobs","1","--color","never"],cwd=root,env=env,capture_output=True,timeout=45,check=True)
    index=json.loads(output.stdout)
    assert index["schema"]==2 and len(index["paths"])==len(set(index["paths"]))
    seen=set();kinds=set();raw=path.read_bytes()
    for row in index["occurrences"]:
        kind,file_id,first,end,identity,name,declaration,*extra=row
        assert 0<=file_id<len(index["paths"]) and declaration in (0,1)
        key=(file_id,identity,first,end);assert key not in seen,key
        seen.add(key)
        if Path(index["paths"][file_id]).resolve()==path.resolve():
            assert raw[first:end].decode("utf-8")==name
            kinds.add(kind)
    assert {"struct","field","local","function"} <= kinds,kinds
    uri=path.as_uri()
    if os.name=="nt":
        uri=uri[:8]+uri[8].lower()+"%3A"+uri[10:] if len(uri)>10 and uri[9]==":" else uri
    c=Client(str(compiler),str(root),env)
    try:
        init=c.request(1,"initialize",{"rootUri":root.as_uri(),"capabilities":{"textDocument":{"semanticTokens":{"requests":{"full":True,"range":True},"tokenTypes":[],"tokenModifiers":[]}}}})
        provider=init["result"]["capabilities"]["semanticTokensProvider"];legend=provider["legend"]
        assert provider["full"] and provider["range"]
        c.notify("initialized",{})
        c.notify("textDocument/didOpen",{"textDocument":{"uri":uri,"languageId":"vyx","version":1,"text":SOURCE}})
        diag=c.diagnostics(uri,1);assert not [d for d in diag if d.get("severity")==1],diag
        full=c.request(2,"textDocument/semanticTokens/full",{"textDocument":{"uri":uri}})
        rows=decode(SOURCE,full["result"]["data"],legend)
        check(rows,"demo","namespace",0)
        check(rows,"MyStruct","struct",1,"declaration")
        check(rows,"field1","property",2,"declaration")
        check(rows,"test","function",5,"declaration")
        check(rows,"param","parameter",5,"declaration")
        check(rows,"param","parameter",6)
        check(rows,"local","variable",6,"readonly")
        check(rows,"mutable","variable",7,"mutable")
        check(rows,"mutable","variable",8,"mutable")
        check(rows,"MyStruct","struct",12)
        check(rows,"field1","property",13)
        check(rows,"value","variable",13,"declaration")
        check(rows,"test","function",14,"functionCall")
        subset=c.request(3,"textDocument/semanticTokens/range",{"textDocument":{"uri":uri},"range":{"start":{"line":12,"character":0},"end":{"line":14,"character":0}}})
        ranged=decode(SOURCE,subset["result"]["data"],legend)
        assert ranged==[r for r in rows if 12<=r[0]<14],(ranged,[r for r in rows if 12<=r[0]<14])
        partial=SOURCE.replace("return test(value);","return te")
        c.notify("textDocument/didChange",{"textDocument":{"uri":uri,"version":2},"contentChanges":[{"text":partial}]})
        errors=c.diagnostics(uri,2);assert any(d.get("severity")==1 for d in errors),errors
        more=c.request(4,"textDocument/semanticTokens/full",{"textDocument":{"uri":uri}})
        fallback=decode(partial,more["result"]["data"],legend)
        check(fallback,"MyStruct","struct",1,"declaration")
        check(fallback,"test","function",5,"declaration")
        check(fallback,"field1","property",2,"declaration")
        check(fallback,"mutable","variable",7,"mutable")
        assert path.read_text(encoding="utf-8")==SOURCE
        c.request(5,"shutdown");c.notify("exit")
        assert c.proc.wait(timeout=10) == 0
        print("LSP semanticTokens: checked struct, field, function call, local, parameter, UTF-16/range, incomplete-document AST fallback passed:",len(rows),"full tokens")
    finally:c.close()

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--compiler",type=Path,required=True);p.add_argument("--clang")
    a=p.parse_args();env=os.environ.copy()
    if a.clang:env["VYX_CLANG"]=a.clang
    with tempfile.TemporaryDirectory(prefix="vyx-highlight-") as tmp:verify(a.compiler.resolve(),env,Path(tmp))
