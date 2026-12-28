"""Bound wide UFCS completion without hiding a late valid name (real stdio)."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from lsp_autoimport import Editor, position

MANIFEST='''[project]
name="ufcs_scale"
default="app"
[targets.app]
kind="exe"
sources=["main.vyx"]
'''
COUNT=2051
CAP=2048
BASE='''module app;
derive(Copy)
struct Counter { pub number:i32 }
impl Counter { pub fn read(&self)->i32 { self.number } }
fn global_probe_unique()->i32 { 7 }
fn irrelevant(x:&str)->i32 { 0 }
'''
BODY='''fn main()->i32 {
    let fixed=Counter { number:7 };
    let result=fixed.read();
    if (result!=7) { return 1; }
    return 0;
}
'''

def fixture():
    # Each declaration is a distinct source-level function signature and
    # the receiver has a real shared-record-reference type, not a fake index.
    functions=''.join(f'fn u{i:04d}(x:&Counter, delta:i32)->i32 {{ x.number + delta }}\n' for i in range(COUNT))
    return BASE+functions+BODY

def timed(editor, method, file, text, marker):
    start=time.perf_counter()
    packet=editor.req(method,{"textDocument":{"uri":editor.source_uri(file)},"position":position(text,marker)})
    elapsed=(time.perf_counter()-start)*1000
    assert "result" in packet,packet
    return packet["result"],elapsed

def verify(compiler, root, env):
    source=fixture();file=root/'main.vyx';file.write_text(source,encoding='utf-8')
    (root/'Vyx.toml').write_text(MANIFEST,encoding='utf-8')
    ed=Editor(compiler,root,dict(env,VYX_LSP_WORKERS='1'))
    try:
        ed.open(file);assert ed.diagnostics(ed.source_uri(file),1)==[]
        def completion(expr):
            edited=source.replace('let result=fixed.read();','let result='+expr+';')
            ed.change(file,edited)
            return timed(ed,'textDocument/completion',file,edited,'let result='+expr)
        broad,broad_ms=completion('fixed.')
        assert isinstance(broad,dict) and broad.get('isIncomplete') is True,(type(broad),str(broad)[:300])
        labels=[x['label'] for x in broad['items']]
        assert len(labels)==CAP and len(set(labels))==CAP,(len(labels),len(set(labels)))
        assert labels[0:2]==['number','read'],labels[:5]
        assert 'u2050' not in labels,labels[-5:]
        assert not set(labels)&{'main','global_probe_unique','irrelevant'},labels[:8]
        tail,tail_ms=completion('fixed.u2050')
        assert type(tail) is list and [x['label'] for x in tail]==['u2050'],tail
        assert tail[0]['textEdit']['newText']=='u2050(${1:delta})',tail
        assert 'i32' in tail[0]['detail'],tail
        global_result,global_ms=completion('global_probe_uni')
        if isinstance(global_result,dict):global_result=global_result['items']
        assert [x['label'] for x in global_result]==['global_probe_unique'],global_result
        edited=source.replace('let result=fixed.read();','let result=fixed.u2050(;')
        ed.change(file,edited)
        sig,sig_ms=timed(ed,'textDocument/signatureHelp',file,edited,'let result=fixed.u2050(')
        assert sig and sig['signatures'],sig
        params=[re.sub(r'\s+','',p['label']) for p in sig['signatures'][0]['parameters']]
        assert params==['delta:i32'] and sig.get('activeParameter')==0,sig
        print(f'UFCS cap: {COUNT} declarations; {CAP} actual unique items, incomplete=true; '
              f'complete exact tail u2050, receiver-free edit/signature; global completion unaffected; '
              f'broad={broad_ms:.2f}ms tail={tail_ms:.2f}ms signature={sig_ms:.2f}ms global={global_ms:.2f}ms',flush=True)
    finally:
        ed.finish();ed.close()
    # Small independent target proves the exact same tail signature and
    # selected expression execute rather than only matching an editor string.
    small=root/'run';small.mkdir();(small/'Vyx.toml').write_text(MANIFEST,encoding='utf-8')
    (small/'main.vyx').write_text(BASE+'fn u2050(x:&Counter,delta:i32)->i32 { x.number+delta }\n'+BODY.replace('fixed.read()','fixed.u2050(5)').replace('result!=7','result!=12'),encoding='utf-8')
    result=subprocess.run([str(compiler),'run','--manifest',str(small/'Vyx.toml'),'--target','app','-j','1'],cwd=small,env=env,capture_output=True,encoding='utf-8',errors='replace',timeout=90)
    assert result.returncode==0,(result.stdout,result.stderr)
    print('UFCS selected tail call native run PASS',flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--compiler',required=True,type=Path);p.add_argument('--clang');a=p.parse_args();env=dict(os.environ)
    if a.clang:env['VYX_CLANG']=a.clang
    with tempfile.TemporaryDirectory(prefix='vyx-ufcs-cap-') as tmp:verify(a.compiler.resolve(strict=True),Path(tmp),env)

if __name__=='__main__':main()