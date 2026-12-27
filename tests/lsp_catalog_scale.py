"""Real workspace catalog completeness, persistence and incremental LSP tests."""
import argparse,json,os,queue,shutil,subprocess,sys,tempfile,time
from pathlib import Path
from lsp import Client
Tree=None


def fixture(root,modules=270,pairs=4):
    src=root/'src';src.mkdir(parents=True)
    (root/'Vyx.toml').write_text('[project]\nname="catalog_scale"\ndefault="lib"\n[targets.lib]\nkind="static"\nsources=["src/*.vyx"]\n',encoding='utf-8')
    for m in range(modules):
        p=src/f'mod_{m:04d}.vyx';rows=[f'module mod_{m:04d};\n']
        for j in range(pairs):
            i=m*pairs+j;rows.append(f'pub struct T{i:07d} {{ pub value:i32 }}\npub fn f{i:07d}(x:T{i:07d})->i32{{return x.value;}}\n')
        p.write_text(''.join(rows),encoding='utf-8')
    return modules*pairs

class Verify:
    def __init__(self,compiler,project,timeout=120,bare=False):
        prior=os.environ.get('PATH','')
        if bare:os.environ['PATH']=str(compiler.parent)+os.pathsep+prior
        try:self.c=Client(compiler.name if bare else compiler,project,dict(os.environ,VYX_LSP_WORKERS='2'))
        finally:
            if bare:os.environ['PATH']=prior
        self.root=project;self.timeout=timeout;self.seq=10
        self.guard=Tree(self.c.proc.pid) if Tree else None
    def req(self,method,params=None,expected='result'):
        self.seq+=1;rid=self.seq;start=time.perf_counter();self.c.send({'jsonrpc':'2.0','id':rid,'method':method,'params':params or {}})
        reply=self.c.matching(lambda m:m.get('id')==rid,timeout=self.timeout);elapsed=(time.perf_counter()-start)*1000
        assert expected in reply,(method,reply)
        return reply[expected],round(elapsed,3)
    def init(self):
        self.req('initialize',{'processId':None,'rootUri':self.root.as_uri(),'capabilities':{'workspace':{'didChangeWatchedFiles':{'dynamicRegistration':True}}}});self.c.notify('initialized',{})
        watch=self.c.matching(lambda m:m.get('method')=='client/registerCapability',timeout=self.timeout)
        assert watch['params']['registrations'][0]['method']=='workspace/didChangeWatchedFiles',watch
        self.c.send({'jsonrpc':'2.0','id':watch['id'],'result':None})
    def exact(self,q,found=True,uri=None):
        result,elapsed=self.req('workspace/symbol',{'query':q})
        assert len(result)==(1 if found else 0),(q,result)
        if found:
            assert result[0]['name']==q,(q,result)
            if uri:assert result[0]['location']['uri'].replace('%2B','+').replace('%2b','+')==uri.replace('%2B','+').replace('%2b','+'),result
        return elapsed
    def stats(self):return self.req('vyx/workspaceIndexStats')[0]
    def changed(self,changes):self.c.notify('workspace/didChangeWatchedFiles',{'changes':changes})
    def close(self):
        try:self.req('shutdown');self.c.notify('exit');assert self.c.proc.wait(timeout=10)==0
        finally:
            if self.guard:
                print(json.dumps({'phase':'owned_tree_guard',**self.guard.stats()}),flush=True);self.guard.close()
            self.c.close()


def verify(compiler,project,n,files,aux_functions,aux_types,timeout=120):
    last=f'f{n-1:07d}';first='f0000000';tail_type=f'T{n-1:07d}';src=project/'src';tail=sorted(src.glob('mod_*.vyx'))[-1];original=tail.read_bytes();tail_uri=tail.as_uri();new_uri=tail.with_name('renamed-last-shard.vyx').as_uri();renamed=tail.with_name('renamed-last-shard.vyx');unique='zz_catalog_edited_function';overlay='zz_catalog_overlay_function';v=Verify(compiler,project,timeout);events={}
    try:
        v.init();events['cold_first_ms']=v.exact(first);events['tail_ms']=v.exact(last);events['tail_type_ms']=v.exact(tail_type)
        base=v.stats();assert base['complete'] and base['diskFiles']==files and base['diskFunctions']==n+aux_functions and base['diskTypes']==n+aux_types,base
        events['complete_stats']=base
        broad,events['broad_ms']=v.req('workspace/symbol',{'query':'f'},expected='error');assert broad['code']==-32000,broad
        page,events['page_tail_ms']=v.req('vyx/workspaceSymbolPage',{'query':'f','offset':n-1,'limit':20});assert any(x['name']==last for x in page['symbols']),page
        # Actual unsaved open overlay must remove old disk declaration, and not
        # change the original file. It is independently restored upon didClose.
        changed_text=original.decode().replace(last,overlay)
        v.c.notify('textDocument/didOpen',{'textDocument':{'uri':tail_uri,'languageId':'vyx','version':1,'text':changed_text}})
        events['overlay_added_ms']=v.exact(overlay);events['overlay_old_hidden_ms']=v.exact(last,False);assert tail.read_bytes()==original
        if files<500: # large optional fixture has cross-module consumer referencing tail; diagnostics expected when edited.
            pass
        v.c.notify('textDocument/didClose',{'textDocument':{'uri':tail_uri}});events['overlay_closed_ms']=v.exact(last)
        # A watched-file edit publishes one new immutable shard, and old exact
        # identity does not leak. The same file is then physically renamed.
        tail.write_bytes(original.replace(last.encode(),unique.encode()));v.changed([{'uri':tail_uri,'type':2}]);events['disk_edit_ms']=v.exact(unique);v.exact(last,False)
        tail.rename(renamed);v.changed([{'uri':tail_uri,'type':3},{'uri':new_uri,'type':1}]);events['disk_rename_ms']=v.exact(unique,uri=new_uri)
        renamed.unlink();v.changed([{'uri':new_uri,'type':3}]);events['disk_delete_ms']=v.exact(unique,False);after=v.stats();assert after['diskFiles']==files-1 and after['diskFunctions']<base['diskFunctions'],after
        tail.write_bytes(original);v.changed([{'uri':tail_uri,'type':1}]);events['disk_restore_ms']=v.exact(last);assert v.stats()==base,(v.stats(),base)
    finally:
        if renamed.exists():renamed.unlink()
        if not tail.exists() or tail.read_bytes()!=original:tail.write_bytes(original)
        v.close()
    # Fresh server process has to validate the persisted index and query the
    # complete graph, not rely on any process-local table.
    fresh=Verify(compiler,project,timeout,bare=True)
    try:fresh.init();events['persistent_reopen_ms']=fresh.exact(last);assert fresh.stats()==base
    finally:fresh.close()
    print(json.dumps(events,indent=2),flush=True)

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--compiler',required=True,type=Path);ap.add_argument('--fixture-copy',type=Path);ap.add_argument('--timeout',type=float,default=120);a=ap.parse_args();exe=a.compiler.resolve()
    if a.fixture_copy:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'build-native-sdk'/'lsp-million-bench'));from bench import Tree
        root=a.fixture_copy.resolve();d=json.loads((root/'fixture.json').read_text());verify(exe,root,d['pairs'],d['source_files'],d['aux_functions'],d['aux_types'],a.timeout)
    else:
        with tempfile.TemporaryDirectory(prefix='vyxc-catalog-') as temp:
            root=Path(temp);n=fixture(root);verify(exe,root,n,270,0,0,a.timeout)
