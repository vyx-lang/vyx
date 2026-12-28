"""Acyclic frontend fusion, cyclic modules, incremental publication and SHA."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

def verify(args,root):
    project=root/"project";project.mkdir();src=project/"src";src.mkdir()
    files={
      "a.vyx":"module cyc.a; use cyc.b; pub fn even(n:i32)->bool {if(n==0){return true;} return odd(n-1);}",
      "b.vyx":"module cyc.b; use cyc.a; pub fn odd(n:i32)->bool {if(n==0){return false;} return even(n-1);}",
      "base.vyx":"module base; fn hidden()->i32{return 42;} pub fn value()->i32{return hidden();}",
      "main.vyx":"module app; use cyc.a; use base; fn main()->i32 {if(even(6)){return value();}return 1;}"
    }
    for name,text in files.items():(src/name).write_text(text,encoding="utf-8")
    (project/"Vyx.toml").write_text('[project]\nname="fusion"\ndefault="app"\n[targets.app]\nsources=["src/*.vyx"]\n',encoding="utf-8")
    common=dict(os.environ,CMAKE_BUILD_TYPE="Release",VYX_CMAKE=str(args.cmake),VYX_NINJA=str(args.ninja),
                VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1")
    if args.runner:common["VYX_JOBS_RUNNER"]=str(args.runner)
    def build(mode,expected=42):
        path=root/mode;path.mkdir(exist_ok=True)
        env=dict(common,VYX_PROJECT_FUSED_FRONTEND="0" if mode=="split" else "1")
        p=subprocess.run([args.compiler,"build","--verbose","-j2","--build-dir",path/"build","--artifact-file",path/"receipt"],
                         cwd=project,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        assert p.returncode==0,p.stdout
        exe=Path((path/"receipt").read_text().strip())
        assert subprocess.run([exe],cwd=project).returncode==expected
        mod=next((path/"build").glob("*/*/work/vyx/modules"))
        return p.stdout,exe,mod
    split,first,old=build("split")
    fused,second,new=build("fused")
    assert "checking, interface and LLVM" not in split,split
    assert fused.count("checking, interface and LLVM")==2,fused
    assert all("Publishing Vyx interface "+name in fused for name in ("cyc.a","cyc.b")),fused
    def hashes(path):
        return {str(f.relative_to(path)):hashlib.sha256(f.read_bytes()).hexdigest()
                for f in path.rglob("*") if f.suffix in (".o",".vyi",".ll")}
    assert hashes(old)==hashes(new)
    assert first.read_bytes()==second.read_bytes()
    interface=new/"interfaces/base.vyi"
    previous=interface.stat().st_mtime_ns
    (new/"objects/base.o.ll").unlink()
    log,_,_=build("fused")
    assert "Compiling Vyx module base (checking, interface and LLVM)" in log,log
    assert "Compiling Vyx module app (checking, interface and LLVM)" not in log,log
    assert interface.stat().st_mtime_ns==previous
    (src/"base.vyx").write_text(files["base.vyx"].replace("42","43"))
    log,_,_=build("fused",43)
    assert "Compiling Vyx module base (checking, interface and LLVM)" in log,log
    assert "Compiling Vyx module app (checking, interface and LLVM)" not in log,log
    assert interface.stat().st_mtime_ns==previous
    (src/"base.vyx").write_text(files["base.vyx"].replace("42","43")+"\npub fn another()->i32{return 9;}")
    log,_,_=build("fused",43)
    assert "Compiling Vyx module app (checking, interface and LLVM)" in log,log
    assert "Publishing Vyx interface cyc.a" not in log,log
    print("Fused/SCC products identical; missing secondary/private edit/API edit correct")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ("compiler","cmake","ninja"):cli.add_argument("--"+name,type=Path,required=True)
    cli.add_argument("--runner",type=Path)
    args=cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx fused graph ") as d:verify(args,Path(d))
