"""Native C/C++/link flags, quoted argv and ABI/output protection."""
import argparse, os, subprocess, tempfile
from pathlib import Path

def verify(compiler,root):
    inc=root/"include directory";inc.mkdir()
    (inc/"constant.h").write_text("#define HEAD 3\n",encoding="utf-8")
    (root/"Vyx.toml").write_text('[project]\nname="native_flags"\ndefault="app"\n[targets.app]\nsources=["main.vyx","a.c","b.cpp"]\n',encoding="utf-8")
    (root/"main.vyx").write_text('module app;extern "C" { fn a()->i32;fn b()->i32;}fn main()->i32{return a()+b();}',encoding="utf-8")
    (root/"a.c").write_text('#include "constant.h"\nint a(void){return VALUE+HEAD;}\n',encoding="utf-8")
    (root/"b.cpp").write_text('#include "constant.h"\nextern "C" int b(){return VALUE+HEAD;}\n',encoding="utf-8")
    env=dict(os.environ,VYX_PROJECT_ENGINE="native",VYX_CMAKE=str(root/"invalid-cmake"),VYX_NINJA=str(root/"invalid-ninja"))
    env["CFLAGS"]='-DVALUE=17 -I"'+inc.as_posix()+'"'
    env["CXXFLAGS"]='-DVALUE=19 -I"'+inc.as_posix()+'"'
    env["LDFLAGS"]="-Wl,/INCREMENTAL:NO" if os.name=="nt" else "-Wl,-dead_strip" if __import__("sys").platform=="darwin" else "-Wl,--build-id=none"
    receipt=root/"artifact"
    def build(code):
        p=subprocess.run([compiler,"build","--verbose","-j2","--artifact-file",receipt],cwd=root,env=env,capture_output=True,text=True,timeout=120)
        log=p.stdout+p.stderr;assert p.returncode==0 and "backend=native" in log and "CMake Error" not in log,log
        product=Path(receipt.read_text().strip())
        assert subprocess.run([product],cwd=root).returncode==code
        return product,log
    first,_=build(42);ts=first.stat().st_mtime_ns
    again,log=build(42);assert first==again and again.stat().st_mtime_ns==ts and "jobs executed 0" in log
    env["CFLAGS"]=env["CFLAGS"].replace("VALUE=17","VALUE=18")
    second,_=build(43);assert second!=first
    env["CFLAGS"]="-target aarch64-linux-android24"
    p=subprocess.run([compiler,"build"], cwd=root,env=env,capture_output=True,text=True)
    assert p.returncode!=0 and "environment flag" in p.stderr
    print("Native quoted C/C++ and linker argv, exact identity, invalid ABI protection: PASS")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--compiler",type=Path,required=True);a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx native flags ") as d:verify(a.compiler.resolve(),Path(d))
