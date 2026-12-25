"""Large CFG borrow analysis uses real workers and preserves first diagnostics."""
import argparse
import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path
from compiler_parallel_frontend import compiler_env


def fixture(n, invalid=False):
    lines = ['struct Pair { left:i32, right:i32 }',
             'fn compute(flag:bool) -> i32 {',
             'var pair=Pair{left:1,right:2}; var total=0;']
    error_lines = []
    for i in range(n):
        if invalid and i in (n//5, 4*n//5):
            lines.append('{ let held=&pair.left;')
            lines.append('pair.left=3; // independent borrow violation')
            error_lines.append(len(lines))
            lines.append('total+=*held; }')
        else:
            lines.append('{ let held=&pair.left; if(flag){total+=*held;}else{total+=pair.right;} pair.left+=1; }')
        if i % 8 == 0:
            lines.append('{ var step=0; while(step<1){ let held=&pair.right; total+=*held; step+=1; } }')
    lines += ['return total;}', 'fn main()->i32{return compute(true);}']
    return '\n'.join(lines)+'\n', error_lines


def invoke(compiler, path, args, profile=False):
    env=compiler_env(compiler,profile)
    env['VYX_COLOR']='never'
    return subprocess.run([str(compiler),str(path),*map(str,args)],cwd=path.parent,env=env,
                          capture_output=True,timeout=150)


def verify(compiler, root, count):
    src=root/'ownership.vyx'; src.write_text(fixture(count)[0],encoding='utf-8')
    outputs=[]
    for n in (1,2,4):
        out=root/f'valid-{n}.mlir'
        p=invoke(compiler,src,['--jobs',n,'--emit=mlir','-o',out],True)
        assert p.returncode==0,p.stderr.decode(errors='replace')
        trace=p.stderr.decode(errors='replace')
        match=re.search(r'ownership_requirements=(\d+) parallel_requirements=(\d+) parallel_bodies=(\d+) actual_workers=(\d+) elapsed_us=(\d+)',trace)
        assert match,trace
        total,parallel,bodies,workers,elapsed=map(int,match.groups())
        if n==1: assert parallel==0 and bodies==0 and workers==1,match.groups()
        else: assert parallel>0 and bodies>0 and 2<=workers<=n,match.groups()
        outputs.append(out.read_bytes())
        print(f'ownership jobs={n}, total={total}, parallel={parallel}, bodies={bodies}, actual={workers}, checker_us={elapsed}',flush=True)
    assert outputs[0]==outputs[1]==outputs[2]
    text,lines=fixture(count,True);src.write_text(text,encoding='utf-8')
    diagnostics=[]
    for n in (1,2,4):
        p=invoke(compiler,src,['--jobs',n,'--emit=mlir','-o',root/f'invalid-{n}.mlir'])
        assert p.returncode==1,p.stderr.decode(errors='replace')
        diagnostics.append(p.stderr)
    assert diagnostics[0]==diagnostics[1]==diagnostics[2],diagnostics
    # Diagnostics may identify the assignment or reference occurrence on
    # its source line, never the independent later failure.
    assert f'ownership.vyx:{lines[0]}:'.encode() in diagnostics[0],diagnostics[0]
    assert b'borrowed' in diagnostics[0],diagnostics[0]
    print('parallel ownership MLIR SHA256:',hashlib.sha256(outputs[0]).hexdigest())
    print('serial/parallel diagnostics identical; earliest independent borrow violation retained')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler',type=Path,required=True)
    p.add_argument('--count',type=int,default=320)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='vyx ownership regions ') as tmp:
        verify(a.compiler.resolve(),Path(tmp),a.count)
