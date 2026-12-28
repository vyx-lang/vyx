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

    def plan(entries, metadata=()):
        path=root/'plan.txt'
        path.write_text(''.join('\n'.join([str(output),str(task),'@label '+hexstr(label),*metadata,*map(str,inputs)])+'\n\n'
                                for output,task,label,inputs in entries),encoding='utf-8')
        return path

    report=root/'report.txt'
    env=dict(os.environ);env.pop('NO_COLOR',None);env.pop('VYX_COLOR',None)
    def run(path, mode, offset, total, ok=True, receipt=report, color='auto', extra=None):
        e=dict(env);e.update(extra or {})
        p=subprocess.run([runner,'4',path,'--native-progress',mode,str(offset),str(total),receipt,color],capture_output=True,timeout=30,env=e)
        assert (p.returncode==0)==ok and not p.stdout,p
        return p.stderr.decode('utf-8')
    def counts(expected, measured=None):
        data=tuple(map(int,report.read_text().splitlines()));assert len(data)==5 and data[:3]==expected,data
        if measured is not None:
            ws,cs=0,0
            for line in measured.splitlines():
                m=re.fullmatch(r'\[\d+/\d+\] (.+) \[(\d+)\.(\d{3}) ms\]',line)
                if not m:continue
                ns=int(m[2])*1_000_000+int(m[3])*1000
                if m[1].startswith('Cache '):cs+=ns
                else:ws+=ns
            assert ws<=data[3]<ws+1000*max(1,expected[0]) and cs<=data[4]<cs+1000*max(1,expected[1]),(data,ws,cs,measured)
        return data
    def plain(text): return re.sub(r'\x1b\[[0-9;]*m','',text)
    def timed(text):return [re.fullmatch(r'\[(\d+)/(\d+)\] (.+) \[(\d+)\.(\d{3}) ms\]',line) for line in text.splitlines()]

    jobs=[job(f'{i}.o','output',delay=0.025*(4-i)) for i in range(4)]
    path=plan([(o,t,f'Compile 测试 {i} to {o}',[]) for i,(o,t) in enumerate(jobs)])
    wall=time.monotonic_ns();cold=run(path,'default',7,12);wall=time.monotonic_ns()-wall
    lines=timed(cold);assert len(lines)==4 and all(lines),cold
    assert [int(m[1]) for m in lines]==[8,9,10,11],cold
    assert {m[3] for m in lines}=={f'Compile 测试 {i} to {o}' for i,(o,t) in enumerate(jobs)},cold
    totals=counts((4,0,4),cold);assert totals[3]>=250_000_000 and totals[4]==0 and wall>=max(int(m[4])*1_000_000+int(m[5])*1000 for m in lines),(totals,wall,cold)
    assert all(t.with_suffix(t.suffix+'.checked').is_file() and o.is_file() for o,t in jobs)
    hot=run(path,'default',7,12);assert '\x1b' not in hot and hot.count('] Cache ')==4 and 'Compile' not in hot,hot
    reuse=counts((0,4,4),hot);assert reuse[3]==0 and reuse[4]<totals[3],(reuse,totals)
    print(f"Measured DAG: outer wall {wall/1e6:.3f} ms, summed executed {totals[3]/1e6:.3f} ms, warm cached lookup {reuse[4]/1e6:.3f} ms (4 tasks)")
    assert run(path,'quiet',7,12)=='';counts((0,4,0))
    forced=run(path,'default',7,12,color='always');assert '\x1b[1;33mCache' in forced and plain(forced).count('] Cache ')==4,forced;counts((0,4,4),plain(forced))
    for mode,extra in [('never',{}),('always',{'NO_COLOR':'1'}),('auto',{'TERM':'dumb'})]:
        result=run(path,'default',7,12,color=mode,extra=extra);assert '\x1b' not in result and result.count('] Cache ')==4,result
    verbose=run(path,'verbose',7,12);assert 'legacy:' not in verbose and 'Compile' not in verbose and verbose.count('] Cache ')==4 and 'jobs executed 0, reused 4' in verbose,verbose;counts((0,4,4))
    jobs[0][0].unlink()
    verbose=run(path,'verbose',7,12)
    assert verbose.count('] Cache ')==3 and verbose.count('legacy:')==1 and 'Compile 测试 0' in verbose,verbose
    counts((1,3,4),verbose)
    legacy=subprocess.run([runner,'4',path,'--native'],capture_output=True,timeout=30)
    assert legacy.returncode==0 and b'jobs executed 0, reused 4' in legacy.stderr,legacy

    # A successful first task can preserve its LLVM output timestamp, so the
    # dependent task is cached after the preceding actual compile completion.
    producer=job('producer.ll','same'); consumer=job('consumer.o','same'); marker=root/'marker'; marker.write_text('old')
    p=plan([(*producer,f'Compile Producer to {producer[0]}',[marker]),(*consumer,f'Compile Consumer to {consumer[0]}',[producer[0]])])
    run(p,'default',0,2);counts((2,0,2))
    time.sleep(0.05); marker.write_text('new')
    mixed=run(p,'default',0,2);assert re.search(r'^\[1/2\] Compile Producer to .* \[\d+\.\d{3} ms\]',mixed,re.M) and re.search(r'^\[2/2\] Cache Consumer to .* \[\d+\.\d{3} ms\]',mixed,re.M),mixed;counts((1,1,2),mixed)

    # Preparation time comes from a real planner interval; changing only
    # timing metadata must not invalidate a task, while @force must do so.
    extra=job('force.o','same');entries=[(*extra,f'Compile forced to {extra[0]}',[])]
    run(plan(entries),'default',0,1);counts((1,0,1))
    began=time.monotonic_ns();time.sleep(.020);prep=time.monotonic_ns()-began
    timed_warm=run(plan(entries,[f'@prepare {prep}']),'default',0,1);wm=counts((0,1,1),timed_warm);assert wm[4]>=prep and 'Cache ' in timed_warm
    forced=run(plan(entries,['@force',f'@prepare {prep}']),'default',0,1);fm=counts((1,0,1),forced);assert fm[3]>=prep and 'Compile ' in forced

    bad=job('bad.o','never',fail=True);p=plan([(*bad,'Must not report success',[])])
    failure=run(p,'default',0,1,ok=False)
    assert 'child diagnostic' in failure and 'legacy:bad.o: command failed (7)' in failure and '[1/1]' not in failure,failure
    assert not report.exists() and not bad[0].exists() and not Path(str(bad[1])+'.checked').exists()
    print('native progress: parallel monotonic labels, quiet, actual cache/compile timings and color, warm/mixed cache, legacy and real failure PASS')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--runner',required=True,type=Path);args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='vyx-native-progress-') as directory:
        verify(args.runner.resolve(),Path(directory))
