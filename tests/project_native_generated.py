"""Native hooks materialize @build source/link/prebuilt inputs before graph execution."""
import argparse, os, subprocess, tempfile
from pathlib import Path

def verify(args, root):
    env=dict(os.environ,VYX_PROJECT_ENGINE="native",VYX_CLANG=str(args.clang),
             VYX_CMAKE=str(root/"forbidden-cmake"),VYX_NINJA=str(root/"forbidden-ninja"))
    for name,func,value in (("one","first",19),("two","second",23)):
        (root/(name+".c")).write_text(f"int {func}(void){{return {value};}}\n",encoding="utf-8")
        subprocess.run([args.clang,"-c",root/(name+".c"),"-o",root/(name+".o")],env=env,check=True)
        subprocess.run([args.ar,"rcs",root/(name+".a"),root/(name+".o")],env=env,check=True)
    (root/"Vyx.toml").write_text("""[project]
name="generated_inputs"
default="app"
[scripts.prepare]
sources=["prepare.c"]
[hooks]
pre-build=["prepare"]
[targets.vendor]
kind="prebuilt"
artifact="@build/one.a"
[targets.app]
kind="exe"
sources=["@build/generated.vyx"]
deps=["vendor"]
libs=["@build/two.a"]
""",encoding="utf-8")
    (root/"prepare.c").write_text(r'''#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int copy(const char *root,const char *name){
 char path[8192];if(snprintf(path,sizeof(path),"%s/%s",root,name)<0)return 1;
 FILE *present=fopen(path,"rb");if(present){fclose(present);return 0;}
 FILE *a=fopen(name,"rb"),*b=fopen(path,"wb");
 if(!a||!b)return 2;char chunk[4096];size_t n;
 while((n=fread(chunk,1,sizeof(chunk),a))!=0){if(fwrite(chunk,1,n,b)!=n)return 3;}
 return fclose(a)||fclose(b);
}
int main(void){
 const char *root=getenv("VYX_BUILD_DIR");if(!root)return 4;
 if(copy(root,"one.a")||copy(root,"two.a"))return 5;
 char path[8192];snprintf(path,sizeof(path),"%s/generated.vyx",root);
 FILE *existing=fopen(path,"rb");if(existing){fclose(existing);return 0;}
 FILE *f=fopen(path,"wb");if(!f)return 6;
 fputs("module generated; extern \"C\" {fn first()->i32;fn second()->i32;} fn main()->i32{return first()+second();}\n",f);
 return fclose(f);
}
''',encoding="utf-8")
    receipt=root/"product.txt"
    def build(*tail,success=True):
        p=subprocess.run([args.compiler,"build","--verbose","-j2",*map(str,tail)],cwd=root,env=env,capture_output=True,text=True,timeout=180)
        log=p.stdout+p.stderr
        assert (p.returncode==0)==success,log
        assert "backend=native" in log and "CMake Error" not in log and "ninja:" not in log,log
        return log
    build("--artifact-file",receipt)
    exe=Path(receipt.read_text().strip());assert subprocess.run([exe],cwd=root).returncode==42
    work=exe.parent.parent;source=(work/"generated.vyx").read_text()
    assert "first()+second()" in source
    assert (work/"one.a").read_bytes()==(root/"one.a").read_bytes()
    assert (work/"two.a").read_bytes()==(root/"two.a").read_bytes()
    mtime=exe.stat().st_mtime_ns
    hot=build("--artifact-file",receipt);assert "jobs executed 0" in hot and exe.stat().st_mtime_ns==mtime
    old=(work/"two.a").read_bytes()
    failed=build("--artifact-file",work/"two.a",success=False)
    assert "overwrite" in failed and (work/"two.a").read_bytes()==old
    print("Native @build source, generated static library and prebuilt archive, no CMake, safe receipt: PASS")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("compiler","clang","ar"):p.add_argument("--"+name,type=Path,required=True)
    args=p.parse_args()
    for name in ("compiler","clang","ar"):setattr(args,name,getattr(args,name).resolve())
    with tempfile.TemporaryDirectory(prefix="vyx-generated-native-") as tmp:verify(args,Path(tmp))
