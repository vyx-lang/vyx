"""Exercise native task DAG argv/env preservation and stable outputs."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

def record(path, label, env, commands, side=()):
    def h(x): return x.encode("utf-8").hex()
    lines=["VYXJOB2",h(label),str(len(side)),*[h(str(v)) for v in side],str(len(env)),*[h(v) for v in env],str(len(commands))]
    for step in commands:
        lines.extend([str(len(step)),*[h(str(v)) for v in step]])
    path.write_text("\n".join(lines)+"\n",encoding="utf-8")

def test(runner, cmake, base):
    writer=base/"writer.py"
    writer.write_text("""import os, pathlib, sys
p=pathlib.Path(sys.argv[1])
if sys.argv[2]=='fail':
    p.write_text('partial')
    raise SystemExit(7)
assert sys.argv[3:]==['a b','a"b','semi;colon','', 'trail\\\\']
assert os.environ['TEST_VYX_DIRECT']==sys.argv[2]
assert os.environ.get('VYX_FRONTEND_JOBS')=='1'
assert os.environ.get('VYX_MLIR_JOBS')=='3'
p.write_text(sys.argv[2])
""",encoding="utf-8")
    jobs=base/"jobs"; jobs.mkdir()
    out=base/"with space"; out.mkdir()
    env=dict(os.environ,VYX_MLIR_JOBS="3")
    env.pop("VYX_FRONTEND_JOBS",None)
    paths=[out/"a.vyi",out/"b.o",out/"c.o"]
    plan=base/"tasks.txt"
    items=[]
    def add(i,label,setting,inputs,mode=None):
        script=jobs/f"{i}.task"
        record(script,label,["TEST_VYX_DIRECT="+setting],
               [[sys.executable,writer,str(paths[i])+".tmp",mode or setting,"a b",'a"b',"semi;colon","","trail\\"]])
        items.append("\n".join([str(paths[i]),str(script),str(script),str(writer),*[str(p) for p in inputs]])+"\n\n")
    add(0,"interface A","alpha",[])
    add(1,"object B","beta",[paths[0]])
    add(2,"object C","gamma",[paths[0]])
    plan.write_text("".join(items),encoding="utf-8")
    cmd=[runner,"2",plan,cmake]
    subprocess.run(cmd,env=env,check=True)
    assert [p.read_text() for p in paths]==["alpha","beta","gamma"]
    old=[p.stat().st_mtime_ns for p in paths]
    subprocess.run(cmd,env=env,check=True)
    assert [p.stat().st_mtime_ns for p in paths]==old
    # Changed job identity still publishes identical interface without
    # invalidating dependent objects.
    time.sleep(0.03)
    with (jobs/"0.task").open("a",encoding="utf-8") as f:f.write("# new source digest\n")
    subprocess.run(cmd,env=env,check=True)
    assert [p.stat().st_mtime_ns for p in paths]==old
    assert not any(p.with_suffix(p.suffix+".tmp").exists() for p in paths)
    # Failed job never publishes its partial output or advances its stamp.
    stamp=jobs/"1.task.checked"; previous=stamp.stat().st_mtime_ns
    time.sleep(0.03)
    record(jobs/"1.task","intentional failure",["TEST_VYX_DIRECT=beta"],
           [[sys.executable,writer,str(paths[1])+".tmp","fail"]])
    result=subprocess.run(cmd,env=env)
    assert result.returncode!=0 and paths[1].read_text()=="beta"
    assert stamp.stat().st_mtime_ns==previous
    assert not Path(str(paths[1])+".tmp").exists()
    print("Native task argv/env, parallel edges, incremental restat and failure publication pass")

def test_multi(runner,cmake,base):
    runner_script=base/"multi.py"
    runner_script.write_text("""import pathlib, sys
out,side=map(pathlib.Path,sys.argv[1:3])
out.write_text('api')
if sys.argv[3]=='ok':side.write_text('llvm')
""")
    jobs=base/"multi-jobs";jobs.mkdir()
    p=base/"interfaces"/"merged.vyi"
    side=base/"objects"/"merged.o.ll"
    result=base/"objects"/"consumer.o"
    producer=jobs/"1.task";consumer=jobs/"2.task"
    def write_producer(mode):
        record(producer,"merged frontend",[],[[sys.executable,runner_script,str(p)+".tmp",str(side)+".tmp",mode]],side=[side])
    write_producer("ok")
    record(consumer,"assemble",[],[[sys.executable,"-c","import pathlib,sys; pathlib.Path(sys.argv[1]).write_text(pathlib.Path(sys.argv[2]).read_text())",str(result)+".tmp",side]])
    plan=base/"multi-plan.txt"
    plan.write_text("\n".join([str(p),str(producer),str(producer),"@output "+str(side).encode().hex(),"",
          str(result),str(consumer),str(consumer),str(p),str(side),"",""]))
    cmd=[runner,"2",plan,cmake]
    subprocess.run(cmd,check=True)
    assert [f.read_text() for f in (p,side,result)]==["api","llvm","llvm"]
    old=p.stat().st_mtime_ns
    side.unlink()
    subprocess.run(cmd,check=True)
    assert side.read_text()=="llvm" and p.stat().st_mtime_ns==old
    previous=(p.read_text(),side.read_text(),(jobs/"1.task.checked").stat().st_mtime_ns)
    time.sleep(.03);write_producer("missing")
    failed=subprocess.run(cmd)
    assert failed.returncode!=0
    assert (p.read_text(),side.read_text(),(jobs/"1.task.checked").stat().st_mtime_ns)==previous
    assert not Path(str(p)+".tmp").exists()
    print("Multi-output producer edges, missing secondary recovery, failed publish atomicity pass")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--runner",type=Path,required=True)
    p.add_argument("--cmake",type=Path,required=True)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx native dag ") as d:
        test(a.runner,a.cmake,Path(d))
        test_multi(a.runner,a.cmake,Path(d))
