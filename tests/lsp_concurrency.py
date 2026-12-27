"""Actual concurrent LSP workers, cancellation and latest-version diagnostics."""
import argparse
import ctypes
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import time

from lsp import Client


def children(pid):
    if sys.platform == 'darwin':
        rows=subprocess.check_output(['ps','-axo','pid=,ppid='],text=True).splitlines()
        return {int(a) for a,b in (row.split() for row in rows if row.strip()) if int(b)==pid}
    if os.name != 'nt':
        try:
            return {int(n) for n in Path(f'/proc/{pid}/task/{pid}/children').read_text().split()}
        except FileNotFoundError:
            return set()
    from ctypes import wintypes
    class Entry(ctypes.Structure):
        _fields_=[('dwSize',wintypes.DWORD),('cntUsage',wintypes.DWORD),
                  ('th32ProcessID',wintypes.DWORD),('th32DefaultHeapID',ctypes.c_size_t),
                  ('th32ModuleID',wintypes.DWORD),('cntThreads',wintypes.DWORD),
                  ('th32ParentProcessID',wintypes.DWORD),('pcPriClassBase',wintypes.LONG),
                  ('dwFlags',wintypes.DWORD),('szExeFile',wintypes.WCHAR*260)]
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes=[wintypes.DWORD,wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype=wintypes.HANDLE
    kernel.Process32FirstW.argtypes=kernel.Process32NextW.argtypes=[wintypes.HANDLE,ctypes.POINTER(Entry)]
    kernel.Process32FirstW.restype=kernel.Process32NextW.restype=wintypes.BOOL
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    snap=kernel.CreateToolhelp32Snapshot(2,0)
    assert snap!=ctypes.c_void_p(-1).value,ctypes.get_last_error()
    try:
        entry=Entry();entry.dwSize=ctypes.sizeof(entry);found=set()
        ok=kernel.Process32FirstW(snap,ctypes.byref(entry))
        while ok:
            if entry.th32ParentProcessID==pid and entry.szExeFile.lower().startswith('vyxc'):
                found.add(entry.th32ProcessID)
            ok=kernel.Process32NextW(snap,ctypes.byref(entry))
        return found
    finally:
        kernel.CloseHandle(snap)


def pid_alive(pid):
    if os.name=='nt':
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];kernel.WaitForSingleObject.restype=wintypes.DWORD
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        handle=kernel.OpenProcess(0x100000,False,pid)
        if not handle:return False
        try:return kernel.WaitForSingleObject(handle,0)==258
        finally:kernel.CloseHandle(handle)
    if Path('/proc').is_dir():
        try:return Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()[0]!='Z'
        except FileNotFoundError:return False
    proc=subprocess.run(['ps','-p',str(pid),'-o','stat='],capture_output=True,text=True)
    return proc.returncode==0 and not proc.stdout.strip().startswith('Z')

def until(predicate, timeout=8):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        value=predicate()
        if value: return value
        time.sleep(.005)
    raise AssertionError('timed out waiting for actual worker process state')


def send_request(client, ident, uri):
    client.send({'jsonrpc':'2.0','id':ident,'method':'textDocument/documentSymbol',
                 'params':{'textDocument':{'uri':uri}}})


def verify(compiler, root, env):
    root.mkdir(exist_ok=True)
    uri=(root/'large.vyx').as_uri()
    source='// 🐦\n'+''.join(f'fn func_{i}()->i32{{return {i};}}\n' for i in range(5000))+'fn main()->i32{return 42;}\n'
    client=Client(compiler,root,dict(env,VYX_LSP_WORKERS='2'))
    def response(i): return client.matching(lambda m: 'id' in m and m['id']==i,timeout=40)
    try:
        assert client.request(1,'initialize',{'processId':None,'rootUri':root.as_uri(),'capabilities':{}})['result']
        client.notify('initialized',{})
        client.notify('textDocument/didOpen',{'textDocument':{'uri':uri,'languageId':'vyx','version':1,'text':source}})
        initial=client.diagnostics(uri,1);assert initial==[],initial[:5]
        until(lambda: not children(client.proc.pid))
        send_request(client,'cancel-me',uri);send_request(client,102,uri)
        two=until(lambda: (p if len(p)>=2 else None) if (p:=children(client.proc.pid)) else None)
        client.notify('$/cancelRequest',{'id':'cancel-me'})
        cancelled=response('cancel-me');assert cancelled['error']['code']==-32800,cancelled
        survived=response(102);assert len(survived['result'])==5001 and any(x['name']=='func_4999' for x in survived['result']),str(survived)[:500]
        until(lambda: not children(client.proc.pid))
        print('two actual worker processes and cancelled one in-flight request without cancelling its peer:',sorted(two),flush=True)
        send_request(client,103,uri)
        active=until(lambda: children(client.proc.pid))
        broken='// 🐦\nfn main()->i32{return unknown_name;}\n'
        latest='// 🐦\nfn main()->i32{return 42;}\n'
        client.notify('textDocument/didChange',{'textDocument':{'uri':uri,'version':2},'contentChanges':[{'text':broken}]})
        client.notify('textDocument/didChange',{'textDocument':{'uri':uri,'version':3},'contentChanges':[{'text':latest}]})
        stale=response(103);assert stale['error']['code']==-32801,stale
        assert client.diagnostics(uri,3)==[]
        assert not any(m.get('method')=='textDocument/publishDiagnostics' and m['params'].get('uri')==uri and m['params'].get('version')==2 for m in client.pending),client.pending
        until(lambda: not children(client.proc.pid))
        # Splitting a Unicode surrogate pair is an invalid incremental edit;
        # the following valid edit still addresses the actual current text.
        client.notify('textDocument/didChange',{'textDocument':{'uri':uri,'version':4},'contentChanges':[{'range':{'start':{'line':0,'character':4},'end':{'line':0,'character':4}},'text':'X'}]})
        client.notify('textDocument/didChange',{'textDocument':{'uri':uri,'version':5},'contentChanges':[{'range':{'start':{'line':1,'character':22},'end':{'line':1,'character':24}},'text':'41'}]})
        assert client.diagnostics(uri,5)==[]
        assert not any(m.get('method')=='textDocument/publishDiagnostics' and m['params'].get('version')==4 for m in client.pending),client.pending
        print('stale in-flight worker invalidated, UTF-16 edit guarded, latest diagnostics v5 only',flush=True)
        client.notify('textDocument/didClose',{'textDocument':{'uri':uri}});assert client.diagnostics(uri)==[]
        assert client.request(900,'shutdown')['result'] is None
        client.notify('exit');assert client.proc.wait(timeout=10)==0
    finally:
        client.close()

    # The one-worker limit is deliberately real, not a mocked executor. A
    # queued request and an active request are independently cancellable.
    client=Client(compiler,root,dict(env,VYX_LSP_WORKERS='1'))
    try:
        assert client.request(1,'initialize',{'processId':None,'rootUri':root.as_uri(),'capabilities':{}})['result']
        client.notify('initialized',{})
        client.notify('textDocument/didOpen',{'textDocument':{'uri':uri,'languageId':'vyx','version':1,'text':source}})
        initial=client.diagnostics(uri,1);assert initial==[],initial[:5]
        until(lambda: not children(client.proc.pid))
        send_request(client,201,uri);begin=until(lambda:children(client.proc.pid))
        send_request(client,202,uri);send_request(client,203,uri)
        client.notify('$/cancelRequest',{'id':202});client.notify('$/cancelRequest',{'id':201})
        for ident in (202,201):
            reply=client.matching(lambda m:m.get('id')==ident,timeout=40)
            assert reply['error']['code']==-32800,reply
        result=client.matching(lambda m:m.get('id')==203,timeout=40)
        assert len(result['result'])==5001
        until(lambda:not children(client.proc.pid))
        assert client.request(900,'shutdown')['result'] is None
        client.notify('exit');assert client.proc.wait(timeout=10)==0
        print('one-worker queue: queued and active cancellation, subsequent request fully completed',sorted(begin),flush=True)
    finally: client.close()

    # Client process death without a shutdown must not leave a compilation
    # process tree alive. Observe real child and grandchild PIDs before killing
    # the owned server. The Windows job/POSIX guardian performs the cleanup.
    client=Client(compiler,root,dict(env,VYX_LSP_WORKERS='1'))
    try:
        assert client.request(1,'initialize',{'processId':None,'rootUri':root.as_uri(),'capabilities':{}})['result']
        client.notify('initialized',{})
        client.notify('textDocument/didOpen',{'textDocument':{'uri':uri,'languageId':'vyx','version':1,'text':source}})
        assert client.diagnostics(uri,1)==[]
        until(lambda:not children(client.proc.pid))
        client.send({"jsonrpc":"2.0","id":301,"method":"textDocument/hover","params":{"textDocument":{"uri":uri},"position":{"line":1,"character":5}}})
        def tree():
            level1=children(client.proc.pid)
            level2=set().union(*(children(p) for p in level1)) if level1 else set()
            return level1|level2 if level2 else None
        owned=until(tree)
        client.proc.kill();client.proc.wait(timeout=10)
        until(lambda:not any(pid_alive(p) for p in owned))
        print('abrupt LSP client exit: real worker and compiler descendant reclaimed',sorted(owned),flush=True)
    finally:client.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--compiler',required=True,type=Path);parser.add_argument('--clang')
    args=parser.parse_args();env=os.environ.copy()
    if args.clang:env['VYX_CLANG']=args.clang
    with tempfile.TemporaryDirectory(prefix='vyx-lsp-workers-') as folder:
        verify(args.compiler.resolve(),Path(folder),env)
