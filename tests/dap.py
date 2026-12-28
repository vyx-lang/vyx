"""Independent standard DAP client driving real Vyx debug-symbol-bearing processes."""
import argparse
import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time


def dap_command(compiler, backend, adapter=None, probe=False):
    args = [compiler, 'dap', '--debugger', backend]
    if adapter:
        args.extend(('--adapter', adapter))
    if probe:
        args.append('--probe')
    return args


class Dap:
    def __init__(self, compiler, backend, adapter, folder):
        self.backend = backend
        self.stderr = (folder / (backend + '-dap.stderr')).open('w+b')
        self.p = subprocess.Popen(dap_command(compiler, backend, adapter),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr, cwd=folder)
        self.queue = queue.Queue(); self.pending = []; self.history = []; self.seq = 0; self.exit_reported = False
        self.reader = threading.Thread(target=self.read, daemon=True); self.reader.start()

    def read(self):
        try:
            while True:
                headers = {}
                while True:
                    line = self.p.stdout.readline()
                    if not line: self.queue.put(None); return
                    if line in (b'\r\n', b'\n'): break
                    key, value = line.decode('ascii').split(':', 1); headers[key.lower()] = value.strip()
                size = int(headers['content-length']); assert 0 < size < 64 * 1024 * 1024
                data = self.p.stdout.read(size); assert len(data) == size
                message = json.loads(data); self.history.append(message); self.queue.put(message)
        except BaseException as exc:
            self.queue.put(exc)

    def send(self, command, arguments=None):
        self.seq += 1
        message = {'seq': self.seq, 'type': 'request', 'command': command, 'arguments': arguments or {}}
        data = json.dumps(message, ensure_ascii=False).encode('utf-8')
        self.p.stdin.write(f'Content-Length: {len(data)}\r\n\r\n'.encode() + data); self.p.stdin.flush()
        return self.seq

    def wait(self, predicate, label):
        deadline = time.monotonic() + 45
        while True:
            for i, item in enumerate(self.pending):
                if predicate(item): return self.pending.pop(i)
            remaining = deadline - time.monotonic()
            if remaining <= 0: raise AssertionError((label, self.history[-20:]))
            try: item = self.queue.get(timeout=remaining)
            except queue.Empty: raise AssertionError((label, self.history[-20:])) from None
            if item is None or isinstance(item, BaseException):
                self.stderr.flush(); self.stderr.seek(0)
                raise AssertionError((label, item, self.history[-20:], self.stderr.read().decode(errors='replace')))
            if predicate(item): return item
            self.pending.append(item)

    def response(self, seq, label='request'):
        message = self.wait(lambda m: m.get('type') == 'response' and m.get('request_seq') == seq, label)
        assert message['success'], (label, message, self.history[-10:])
        return message.get('body') or {}

    def request(self, command, arguments=None):
        return self.response(self.send(command, arguments), command)

    def event(self, name):
        return self.wait(lambda m: m.get('type') == 'event' and m.get('event') == name, name).get('body') or {}

    def initialize(self):
        caps = self.request('initialize', {'adapterID': 'vyx', 'clientID': 'independent-vyx-test',
            'linesStartAt1': True, 'columnsStartAt1': True, 'pathFormat': 'path',
            'supportsVariableType': True, 'supportsVariablePaging': False, 'supportsRunInTerminalRequest': False})
        assert caps.get('supportsConfigurationDoneRequest'), caps
        return caps

    def close(self, terminate=False):
        if self.p.poll() is None:
            try: self.request('disconnect', {'terminateDebuggee': terminate})
            except (AssertionError, BrokenPipeError):
                if self.p.poll() is None: raise
        try: self.p.wait(timeout=10)
        except subprocess.TimeoutExpired: self.p.terminate(); self.p.wait(timeout=10)
        status = self.p.returncode
        if status != 0:
            if not self.exit_reported:
                print(f"{self.backend} adapter process exited abnormally after disconnect: {status} (0x{status & 0xffffffff:08X})", flush=True)
                self.exit_reported = True
            if os.environ.get("VYX_DAP_REQUIRE_CLEAN_EXIT") == "1":
                raise AssertionError(f"adapter shutdown returned {status}")

    def cleanup(self):
        if self.p.poll() is None:
            self.p.terminate()
            try: self.p.wait(timeout=5)
            except subprocess.TimeoutExpired: self.p.kill(); self.p.wait()
        self.stderr.close()


def compile(compiler, source, product):
    p = subprocess.run([compiler, source, '-g', '--emit=exe', '-o', product], cwd=source.parent,
                       capture_output=True, timeout=90)
    assert p.returncode == 0, (p.stdout, p.stderr)
    assert product.is_file()
    if os.name == 'nt':
        pdb = Path(str(product) + '.pdb')
        assert pdb.read_bytes().startswith(b'Microsoft C/C++ MSF'), pdb


def top(client):
    threads = client.request('threads')['threads']; assert threads
    tid = threads[0]['id']; frames = client.request('stackTrace', {'threadId': tid, 'startFrame': 0, 'levels': 20})['stackFrames']; assert frames
    return tid, frames


def variables(client, frame):
    scopes = client.request('scopes', {'frameId': frame['id']})['scopes']; assert scopes
    out = {}
    for scope in scopes:
        if scope.get('variablesReference', 0)>0 and not scope.get('expensive'):
            values = client.request('variables', {'variablesReference': scope['variablesReference']})['variables']
            for v in values: out[v['name']] = v
    return out


def expect_value(values, name, value):
    assert name in values, (name, values)
    actual = values[name]['value']; assert actual.strip() == str(value), (name, actual)
    return values[name]


def set_breakpoints(client, source, *lines):
    result = client.request('setBreakpoints', {'source': {'name': source.name, 'path': str(source)},
                           'breakpoints': [{'line': line} for line in lines]})['breakpoints']
    assert len(result) == len(lines) and all(bp.get('verified') for bp in result), result
    return result


def test_launch(compiler, backend, adapter, root):
    source = root / 'debug.vyx'; executable = root / ('debug.exe' if os.name=='nt' else 'debug')
    source.write_text('''struct Pair { left:i32, right:i32 }
fn add(a:i32,b:i32)->i32 {
    var c=a+b;
    let pair=Pair { left:a, right:b };
    c += pair.left - a + 1;
    return c;
}
fn main()->i32 {
    var counter=20;
    counter=add(counter,21);
    let result=counter;
    return result;
}
''', encoding='utf-8')
    compile(compiler, source, executable)
    assert subprocess.run([executable], cwd=root, timeout=15).returncode==42
    d = Dap(compiler, backend, adapter, root)
    try:
        d.initialize()
        args = {'program': str(executable), 'cwd': str(root), 'args': [], 'disableASLR': False}
        if backend=='gdb':
            d.event('initialized'); args['stopAtBeginningOfMainSubprogram']=True
            d.request('launch', args); d.event('stopped')
            set_breakpoints(d, source, 10, 5); d.request('configurationDone')
            tid,_=top(d); d.request('continue',{'threadId':tid});d.event('stopped')
        else:
            args['stopOnEntry']=False; launched=d.send('launch', args); d.event('initialized')
            set_breakpoints(d, source, 10, 5); d.request('configurationDone');d.response(launched,'launch');d.event('stopped')
        tid,frames=top(d); frame=frames[0]
        assert frame['line']==10 and 'main' in frame['name'] and Path(frame['source']['path']).name==source.name,frame
        expect_value(variables(d,frame),'counter',20)
        evaluated=d.request('evaluate',{'expression':'counter','frameId':frame['id'],'context':'watch'})
        assert '20' in evaluated['result'],evaluated
        d.request('stepIn',{'threadId':tid});d.event('stopped');tid,frames=top(d);assert 'add' in frames[0]['name'],frames
        # Stop at the real instruction corresponding to the update statement.
        for _ in range(6):
            if frames[0]['line']==5: break
            d.request('next',{'threadId':tid});d.event('stopped');tid,frames=top(d)
        frame=frames[0];assert 'add' in frame['name'] and frame['line']==5,frames
        values=variables(d,frame);expect_value(values,'a',20);expect_value(values,'b',21);expect_value(values,'c',41)
        pair=values.get('pair'); assert pair and pair.get('variablesReference',0)>0,values
        children={v['name']:v for v in d.request('variables',{'variablesReference':pair['variablesReference']})['variables']}
        expect_value(children,'left',20);expect_value(children,'right',21)
        # Some native debuggers stop at multiple statement/column ranges on one
        # source line. Advance to the real return statement before asserting
        # the completed store, while retaining a hard bound on stepping.
        for _ in range(6):
            d.request('next',{'threadId':tid});d.event('stopped');tid,frames=top(d)
            if frames[0]['line']==6: break
        assert frames[0]['line']==6,frames
        expect_value(variables(d,frames[0]),'c',42)
        d.request('stepOut',{'threadId':tid});d.event('stopped');tid,frames=top(d);assert 'main' in frames[0]['name'],frames
        d.request('continue',{'threadId':tid});d.event('terminated'); exited=d.event('exited')
        assert exited.get('exitCode')==42,exited
        d.close();print(f'{backend} launch: source breakpoints, threads, stack, real scalars/record fields, evaluate, step in/over/out, continue, exit 42 PASS')
    finally:
        try: d.close(terminate=True)
        except (AssertionError, BrokenPipeError): pass
        d.cleanup()


def test_condition(compiler, backend, adapter, root):
    source=root/'conditional.vyx'; executable=root/('conditional.exe' if os.name=='nt' else 'conditional')
    source.write_text('''fn main()->i32 {
    var i=0;
    var sum=0;
    while(i<3){
        sum += i;
        i += 1;
    }
    return sum+39;
}
''',encoding='utf-8')
    compile(compiler,source,executable)
    assert subprocess.run([executable],cwd=root,timeout=15).returncode==42
    d=Dap(compiler,backend,adapter,root)
    try:
        caps=d.initialize()
        assert caps.get('supportsConditionalBreakpoints'),caps
        args={'program':str(executable),'cwd':str(root),'args':[],'disableASLR':False}
        if backend=='gdb':
            d.event('initialized');args['stopAtBeginningOfMainSubprogram']=True
            d.request('launch',args);d.event('stopped')
        else:
            args['stopOnEntry']=False;launched=d.send('launch',args);d.event('initialized')
        result=d.request('setBreakpoints',{'source':{'name':source.name,'path':str(source)},
                                          'breakpoints':[{'line':5,'condition':'i == 2'}]})['breakpoints']
        assert len(result)==1 and result[0].get('verified'),result
        d.request('configurationDone')
        if backend=='gdb':
            tid,_=top(d);d.request('continue',{'threadId':tid})
        else: d.response(launched,'conditional launch')
        stop=d.event('stopped');tid,frames=top(d)
        assert frames[0]['line']==5,(stop,frames)
        values=variables(d,frames[0]);expect_value(values,'i',2);expect_value(values,'sum',1)
        d.request('continue',{'threadId':tid});d.event('terminated');assert d.event('exited')['exitCode']==42
        d.close();print(f'{backend} conditional breakpoint: false iterations skipped, i=2 sum=1, exit 42 PASS')
    finally:
        try: d.close(terminate=True)
        except (AssertionError,BrokenPipeError): pass
        d.cleanup()

def test_abrupt_client_exit(compiler,backend,adapter,root):
    """The launched target belongs to this disposable live adapter, not the user."""
    import ctypes
    import signal
    source=root/'client-lost.vyx'; executable=root/('client-lost.exe' if os.name=='nt' else 'client-lost')
    if os.name=='nt':
        source.write_text('extern "C" { fn Sleep(ms:u32)->void; }\nfn main()->i32 { Sleep(15000); return 42; }\n')
    else:
        source.write_text('extern "C" { fn sleep(seconds:u32)->u32; }\nfn main()->i32 { let ignored=sleep(15); return 42; }\n')
    compile(compiler,source,executable)
    d=Dap(compiler,backend,adapter,root);pid=None;handle=None;start=None
    try:
        d.initialize()
        args={'program':str(executable),'cwd':str(root),'args':[], 'disableASLR':False}
        if backend=='gdb':
            d.event('initialized');args['stopAtBeginningOfMainSubprogram']=True
            d.request('launch',args);d.event('stopped');d.request('configurationDone')
        else:
            args['stopOnEntry']=True;launch=d.send('launch',args);d.event('initialized');d.request('configurationDone');d.response(launch,'abort launch');d.event('stopped')
        process=d.event('process');pid=process.get('systemProcessId');assert isinstance(pid,int) and pid>0,process
        if os.name=='nt':
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            kernel.OpenProcess.restype=ctypes.c_void_p;kernel.OpenProcess.argtypes=[ctypes.c_uint32,ctypes.c_int,ctypes.c_uint32]
            kernel.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_uint32];kernel.WaitForSingleObject.restype=ctypes.c_uint32
            kernel.CloseHandle.argtypes=[ctypes.c_void_p];kernel.TerminateProcess.argtypes=[ctypes.c_void_p,ctypes.c_uint32]
            handle=kernel.OpenProcess(0x100000|1,False,pid);assert handle,ctypes.get_last_error()
            alive=lambda:kernel.WaitForSingleObject(handle,0)==258
        elif Path('/proc').is_dir():
            stat=Path(f'/proc/{pid}/stat');initial=stat.read_text().rsplit(')',1)[1].split();start=initial[19]
            def alive():
                try:
                    values=stat.read_text().rsplit(')',1)[1].split()
                    return values[0]!='Z' and values[19]==start
                except FileNotFoundError:return False
        else:
            def alive():
                check=subprocess.run(['ps','-p',str(pid),'-o','stat='],capture_output=True,text=True)
                return check.returncode==0 and not check.stdout.strip().startswith('Z')
        assert alive()
        # Simulate a client which disappears without sending disconnect.
        d.p.kill();d.p.wait(timeout=10)
        deadline=time.monotonic()+5
        while alive() and time.monotonic()<deadline:time.sleep(.03)
        assert not alive(),f'owned debuggee {pid} survived abrupt adapter wrapper exit'
        print(f'{backend} abrupt client exit: disposable launched debuggee cleaned up (PID {pid}) PASS')
    finally:
        d.cleanup()
        if handle:
            if kernel.WaitForSingleObject(handle,0)==258:kernel.TerminateProcess(handle,1)
            kernel.CloseHandle(handle)
        elif pid and start and Path(f'/proc/{pid}/stat').exists():
            try:
                if alive():os.kill(pid,signal.SIGKILL)
            except ProcessLookupError:pass

def test_attach(compiler, backend, adapter, root):
    source=root/'attach.vyx'; executable=root/('attach.exe' if os.name=='nt' else 'attach')
    if os.name=='nt':
        text='''extern "C" { fn Sleep(ms:u32)->void; }
fn main()->i32 {
    var value=9;
    Sleep(2500);
    value+=3;
    return value;
}
'''; line=5
    else:
        # Permit only this disposable test process to be ptrace-attached by
        # the sibling adapter under Linux Yama; no change to system policy.
        text='''extern "C" { fn sleep(seconds:u32)->u32; fn prctl(option:i32,a:usize,b:usize,c:usize,d:usize)->i32; }
fn main()->i32 {
    if(prctl(1499557217,(-1i64) as usize,0,0,0)!=0){return 99;}
    var value=9;
    let ignored=sleep(3);
    value+=3;
    return value;
}
'''; line=6
    source.write_text(text);compile(compiler,source,executable)
    target=subprocess.Popen([executable],cwd=root); time.sleep(.15)
    d=Dap(compiler,backend,adapter,root)
    try:
        d.initialize(); attach={'program':str(executable),'pid':target.pid,'stopOnEntry':True}
        if backend=='gdb':
            d.event('initialized');d.request('attach',attach);d.event('stopped');set_breakpoints(d,source,line);d.request('configurationDone')
        else:
            req=d.send('attach',attach);d.event('initialized');set_breakpoints(d,source,line);d.request('configurationDone');d.response(req,'attach');d.event('stopped')
        tid,frames=top(d);d.request('continue',{'threadId':tid});d.event('stopped');tid,frames=top(d)
        assert frames[0]['line']==line,frames;expect_value(variables(d,frames[0]),'value',9)
        d.close(terminate=False);assert target.wait(timeout=15)==12
        print(f'{backend} attach: attached real PID, source breakpoint, local value, detached without killing (exit 12) PASS')
    finally:
        d.cleanup()
        if target.poll() is None:target.terminate();target.wait(timeout=10)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--compiler',type=Path,required=True);parser.add_argument('--backend',choices=('lldb','gdb'),required=True);parser.add_argument('--adapter',default='')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='vyx-dap-') as directory:
        root=Path(directory)
        compiler=args.compiler.resolve()
        probe=subprocess.run(dap_command(compiler,args.backend,args.adapter,probe=True),capture_output=True,timeout=20)
        assert probe.returncode==0,(probe.stdout,probe.stderr,probe.returncode)
        report=json.loads(probe.stdout);assert report['available'] and report['capabilities']['supportsConfigurationDoneRequest'],report
        if not report.get("cleanExit", False):
            print(f"{args.backend} probe adapter process exited abnormally: {report.get('exitStatus')}", flush=True)
            assert os.environ.get("VYX_DAP_REQUIRE_CLEAN_EXIT") != "1", report
        missing=root/'nonexistent-native-adapter'
        result=subprocess.run([compiler,'dap','--debugger',args.backend,'--adapter',missing],capture_output=True,timeout=15)
        assert result.returncode!=0 and not result.stdout and b'cannot launch native DAP debugger' in result.stderr, result
        test_launch(compiler,args.backend,args.adapter,root);test_condition(compiler,args.backend,args.adapter,root);test_attach(compiler,args.backend,args.adapter,root);test_abrupt_client_exit(compiler,args.backend,args.adapter,root)
