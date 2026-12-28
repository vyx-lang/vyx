"""Real native runner completion/cache/failure receipts, without a compiler."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


def verify(runner, root):
    def hexstr(value): return str(value).encode('utf-8').hex()
    def job(name, text, delay=0, fail=False):
        output=root/name; task=root/(name+'.task')
        body=('import pathlib,sys,time;time.sleep(float(sys.argv[2]));'
              + ('sys.stderr.write("child diagnostic: fixture failure\\n");sys.exit(7)' if fail
                 else 'pathlib.Path(sys.argv[1]).write_text(sys.argv[3])'))
        cmd=[sys.executable,'-c',body,str(output)+'.tmp',str(delay),text]
        task.write_text('\n'.join(['VYXJOB2',hexstr('legacy:'+name),'0','0','1',str(len(cmd)),*map(hexstr,cmd)])+'\n',encoding='utf-8')
        return output,task

    def plan(entries):
        path=root/'plan.txt'
        path.write_text(''.join('\n'.join([str(output),str(task),'@label '+hexstr(label),*map(str,inputs)])+'\n\n'
                                for output,task,label,inputs in entries),encoding='utf-8')
        return path

    report=root/'report.txt'
    def run(path, mode, offset, total, ok=True, receipt=report):
        p=subprocess.run([runner,'4',path,'--native-progress',mode,str(offset),str(total),receipt],capture_output=True,timeout=30)
        assert (p.returncode==0)==ok and not p.stdout,p
        return p.stderr.decode('utf-8')
    def counts(expected): assert tuple(map(int,report.read_text().splitlines()))==expected,report.read_text()

    jobs=[job(f'{i}.o','output',delay=0.025*(4-i)) for i in range(4)]
    path=plan([(o,t,f'Compile 测试 {i}',[]) for i,(o,t) in enumerate(jobs)])
    cold=run(path,'default',7,12)
    lines=cold.splitlines(); assert len(lines)==4,lines
    assert [int(re.match(r'\[(\d+)/12\]',s)[1]) for s in lines]==[8,9,10,11],lines
    assert {s.split('] ',1)[1] for s in lines}=={f'Compile 测试 {i}' for i in range(4)},lines
    counts((4,0,4));assert all(t.with_suffix(t.suffix+'.checked').is_file() and o.is_file() for o,t in jobs)
    assert run(path,'default',7,12)=='';counts((0,4,0))
    assert run(path,'quiet',7,12)=='';counts((0,4,0))
    verbose=run(path,'verbose',7,12);assert 'legacy:' not in verbose and 'Compile' not in verbose and verbose.count('] Reuse ')==4 and 'jobs executed 0, reused 4' in verbose,verbose;counts((0,4,4))
    jobs[0][0].unlink()
    verbose=run(path,'verbose',7,12)
    assert verbose.count('] Reuse ')==3 and verbose.count('legacy:')==1 and 'Compile 测试 0 (legacy:0.o)' in verbose,verbose
    counts((1,3,4))
    legacy=subprocess.run([runner,'4',path,'--native'],capture_output=True,timeout=30)
    assert legacy.returncode==0 and b'jobs executed 0, reused 4' in legacy.stderr,legacy

    # A successful first task can preserve its LLVM output timestamp, so the
    # dependent task is cached after the final visible completion.
    producer=job('producer.ll','same'); consumer=job('consumer.o','same'); marker=root/'marker'; marker.write_text('old')
    p=plan([(*producer,'Producer',[marker]),(*consumer,'Consumer',[producer[0]])])
    run(p,'default',0,2);counts((2,0,2))
    time.sleep(0.05); marker.write_text('new')
    mixed=run(p,'default',0,2);assert mixed=='[1/2] Producer\n' or mixed=='[1/2] Producer\r\n',mixed;counts((1,1,1))

    bad=job('bad.o','never',fail=True);p=plan([(*bad,'Must not report success',[])])
    failure=run(p,'default',0,1,ok=False)
    assert 'child diagnostic' in failure and 'legacy:bad.o: command failed (7)' in failure and '[1/1]' not in failure,failure
    assert not report.exists() and not bad[0].exists() and not Path(str(bad[1])+'.checked').exists()
    print('native progress: parallel monotonic labels, quiet, warm/mixed cache, legacy and real failure PASS')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--runner',required=True,type=Path);args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='vyx-native-progress-') as directory:
        verify(args.runner.resolve(),Path(directory))
