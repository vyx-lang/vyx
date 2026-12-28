"""Native project module DAG: no CMake, SCC, exact incremental content, C depfiles."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

def verify(args, root):
    root = root.resolve()
    src = root / "src"
    src.mkdir()
    (root / "Vyx.toml").write_text(
        '[project]\nname="native_modules"\ndefault="app"\n'
        '[targets.lib]\nkind="static"\nsources=["src/a.vyx","src/b.vyx","src/value.vyx","src/foreign.c"]\n'
        '[targets.app]\nkind="exe"\nsources=["src/main.vyx"]\ndeps=["lib"]\n',
        encoding="utf-8")
    (src / "a.vyx").write_text(
        'module cyc.a; use cyc.b; pub fn even(n:i32)->bool {if(n==0){return true;} return odd(n-1);}',encoding="utf-8")
    (src / "b.vyx").write_text(
        'module cyc.b; use cyc.a; pub fn odd(n:i32)->bool {if(n==0){return false;} return even(n-1);}',encoding="utf-8")
    value=src/"value.vyx"
    value.write_text('module value; extern "C" {fn foreign_value()->i32;} fn private_value()->i32{return 1;} pub fn answer()->i32{return private_value()+foreign_value();}',encoding="utf-8")
    (src / "foreign.c").write_text('#include "value.h"\nint foreign_value(void){return FOREIGN;}\n',encoding="utf-8")
    header=src/"value.h"; header.write_text('#define FOREIGN 41\n',encoding="utf-8")
    (src / "main.vyx").write_text('module app; use cyc.a; use value; fn main()->i32 {if(even(6)){return answer();}return 1;}',encoding="utf-8")
    poison=root/"NOT_A_BUILD_TOOL"
    env=dict(os.environ,VYX_CMAKE=str(poison),VYX_NINJA=str(poison),
             VYX_PROJECT_ENGINE="native",VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1")
    if args.runner:env["VYX_JOBS_RUNNER"]=str(args.runner.resolve())
    if args.clang:env["VYX_CLANG"]=str(args.clang.resolve())
    artifact=root/"artifact.txt"

    def cli(*tail, ok=True):
        p=subprocess.run([str(args.compiler),str(tail[0]),"--verbose",*map(str,tail[1:])],cwd=root,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        if ok: assert p.returncode==0,p.stdout
        else: assert p.returncode!=0,p.stdout
        assert "NOT_A_BUILD_TOOL" not in p.stdout,p.stdout
        assert "CMake Error" not in p.stdout and "ninja:" not in p.stdout,p.stdout
        return p.stdout

    def build(expected):
        log=cli("build","-j2","--artifact-file",artifact)
        executable=Path(artifact.read_text(encoding="utf-8").strip())
        rc=subprocess.run([str(executable)],cwd=root).returncode
        assert rc==expected,(rc,expected,log)
        return log

    initial=build(42)
    assert "Publishing Vyx interface cyc.a" in initial and "Publishing Vyx interface cyc.b" in initial,initial
    assert "Compiling Vyx module value (checking, interface and LLVM)" in initial,initial
    hot=build(42)
    assert "Compiling Vyx module" not in hot and "Publishing Vyx interface" not in hot,hot

    # Private body edit with old timestamp restored: hash/snapshot detects
    # content and public interface remains stable, so app does not rebuild.
    old=value.stat();value.write_text(value.read_text().replace("return 1;","return 2;"),encoding="utf-8")
    os.utime(value,ns=(old.st_atime_ns,old.st_mtime_ns))
    log=build(43)
    assert "Compiling Vyx module value" in log and "Compiling Vyx module app" not in log,log

    # Header-only change restored to old mtime: native depfile is a live
    # input to the C task and the executable is relinked.
    old=header.stat();header.write_text("#define FOREIGN 42\n",encoding="utf-8")
    os.utime(header,ns=(old.st_atime_ns,old.st_mtime_ns))
    build(44)

    # An exported interface change correctly invalidates downstream app.
    value.write_text(value.read_text()+' pub fn extra()->i32{return 99;}',encoding="utf-8")
    log=build(44)
    assert "Compiling Vyx module app" in log,log

    cli("check","-j2")
    # Build and check trees have duplicate VYIs for the same modules. The
    # explicit DAG must never discover either tree through cwd scanning.
    cli("check","-j2")
    recheck=cli("check","-j2")
    assert not any(line.startswith("Checking ") for line in recheck.splitlines()),recheck
    old=header.stat();header.write_text("#error intentional bad header\n",encoding="utf-8")
    os.utime(header,ns=(old.st_atime_ns,old.st_mtime_ns))
    assert "intentional bad header" in cli("check","-j2",ok=False)
    header.write_text("#define FOREIGN 42\n",encoding="utf-8")
    cli("check","-j2")
    (src/"foreign.c").write_text("this is not valid C\n",encoding="utf-8")
    cli("check","-j2",ok=False)
    (src/"foreign.c").write_text('#include "value.h"\nint foreign_value(void){return FOREIGN;}\n',encoding="utf-8")

    # Actual SDK package exists but undeclared import must not build.
    (src/"main.vyx").write_text('module app; use std.math; fn main()->i32{return 0;}',encoding="utf-8")
    error=cli("check","-j2",ok=False)
    assert "std.math" in error and "std:math" in error and "dependencies" in error and "deps" in error,error

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler",type=Path,required=True)
    p.add_argument("--runner",type=Path)
    p.add_argument("--clang",type=Path)
    args=p.parse_args();args.compiler=args.compiler.resolve()
    with tempfile.TemporaryDirectory(prefix="vyx native module DAG ") as d:verify(args,Path(d))
    print("Native module DAG, SCC, exact incremental edits, C headers, SDK diagnostic: PASS")
