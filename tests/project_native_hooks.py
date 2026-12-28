"""Native project hook integration: phase ordering, exact argv and scoped env."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

PHASES=("pre-build","pre-configure","post-configure","pre-compile",
        "post-compile","pre-link","post-link","post-build")
ARGS=["a b","","x;y",'"quoted"',"trailing\\",'back\\"quote',"a\tb","汉字"]

HOOK_C=r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>
#endif
static int args_ok(int argc,char **argv) {
#ifdef _WIN32
    const wchar_t *expected[]={L"a b",L"",L"x;y",L"\"quoted\"",L"trailing\\",L"back\\\"quote",L"a\tb",L"\x6c49\x5b57"};
    int n=0; wchar_t **w=CommandLineToArgvW(GetCommandLineW(), &n);
    if(!w)return 0;
    int ok=n==9;
    for(int i=1;ok&&i<n;i++) ok=wcscmp(w[i],expected[i-1])==0;
    LocalFree(w); return ok;
#else
    const char *expected[]={"a b","","x;y","\"quoted\"","trailing\\","back\\\"quote","a\tb","\xe6\xb1\x89\xe5\xad\x97"};
    if(argc!=9)return 0;
    for(int i=1;i<argc;i++) if(strcmp(argv[i],expected[i-1])) return 0;
    return 1;
#endif
}
static int field(FILE *f,const char *s) {
    if(!s)return fprintf(f,"-1:")!=3;
    size_t n=strlen(s);
    return fprintf(f,"%zu:",n)<0 || fwrite(s,1,n,f)!=n;
}
int main(int argc,char **argv) {
    if(!args_ok(argc,argv))return 71;
    const char *log=getenv("VYX_HOOK_TEST_LOG");
    if(!log)return 72;
    FILE *marker=fopen("owner.marker","rb");
    if(!marker)return 73;
    char name[64]={0}; if(!fgets(name,sizeof(name),marker)){fclose(marker);return 74;} fclose(marker);
    if(!getenv("VYX_PROJECT_NAME")||strcmp(name,getenv("VYX_PROJECT_NAME")))return 75;
    const char *keys[]={"VYX_BUILD_PHASE","VYX_PROJECT_NAME","VYX_PROJECT_ROOT","VYX_PROJECT_VERSION",
      "VYX_BUILD_DIR","VYX_BUILD_HOST","VYX_BUILD_TRIPLET","VYX_TARGET_TRIPLE","VYX_BUILD_SYSTEM",
      "VYX_BUILD_TARGETS","VYX_BUILD_JOBS","VYX_BUILD_CLANG","VYX_BUILD_MLIR_OPT",
      "VYX_PROJECT_METADATA","VYX_HOOK_PROJECTS","VYX_ARTIFACTS","VYX_ARTIFACT"};
    FILE *f=fopen(log,"ab");if(!f)return 76;
    for(size_t i=0;i<sizeof(keys)/sizeof(keys[0]);i++)
        if(field(f,getenv(keys[i]))){fclose(f);return 77;}
    return fclose(f)!=0?78:0;
}
'''

def read_records(log):
    raw=log.read_bytes();pos=0;fields=[]
    while pos<len(raw):
        end=raw.index(b":",pos);n=int(raw[pos:end]);pos=end+1
        if n<0:fields.append(None)
        else:
            fields.append(raw[pos:pos+n].decode("utf-8"));pos+=n
    assert len(fields)%17==0
    return [fields[i:i+17] for i in range(0,len(fields),17)]

def verify(args,root):
    dep=root/"dep owner";dep.mkdir()
    for directory,name in ((root,"home"),(dep,"dependency")):
        (directory/"owner.marker").write_text(name,encoding="ascii")
        (directory/"hook.c").write_text(HOOK_C,encoding="ascii")
    (dep/"library.vyx").write_text("module lib; pub fn answer()->i32{return 42;}",encoding="utf-8")
    (root/"app.vyx").write_text("module app; use lib; fn main()->i32{return answer();}",encoding="utf-8")
    (root/"stop.vyx").write_text("fn main()->i32{return 9;}",encoding="utf-8")
    common=('[scripts.record]\nsources=["hook.c"]\nargs='+json.dumps(ARGS,ensure_ascii=False)+
            '\n[scripts.record.systems.windows]\nlibs=["shell32"]\n[hooks]\n')
    def manifest(directory,header,fail=False):
        phases=[]
        for phase in PHASES:
            entries=["record"]
            if directory==root and phase=="pre-build":entries.append("record")
            if directory==root and phase=="post-compile" and fail:entries.append("stop.vyx")
            phases.append(f"{phase}={json.dumps(entries)}")
        (directory/"Vyx.toml").write_text(header+common+"\n".join(phases)+"\n",encoding="utf-8")
    manifest(dep,'[project]\nname="dependency"\nversion="1.0.0"\n[targets.lib]\nkind="static"\nsources=["library.vyx"]\n')
    home='[project]\nname="home"\nversion="1.0.0"\ndefault="app"\n[dependencies]\nlib={path="dep owner",target="lib"}\n[targets.app]\nkind="exe"\nsources=["app.vyx"]\ndeps=["lib"]\n'
    manifest(root,home)
    log=root/"actual hooks.bin"
    env=dict(os.environ,VYX_PROJECT_ENGINE="native",VYX_CMAKE=str(root/"forbidden-cmake"),
             VYX_NINJA=str(root/"forbidden-ninja"),VYX_HOOK_TEST_LOG=str(log),
             VYX_ARTIFACT="inherited-value-must-not-leak",VYX_HOOK_PROJECTS='["earlier ancestor"]')
    if args.runner:env["VYX_JOBS_RUNNER"]=str(args.runner.resolve())
    def build(receipt,ok=True):
        p=subprocess.run([str(args.compiler),"build","-j2","--artifact-file",str(receipt)],cwd=root,env=env,
                         capture_output=True,text=True,timeout=600)
        msg=p.stdout+p.stderr
        assert (p.returncode==0)==ok,(p.returncode,msg)
        assert "legacy-cmake" not in msg and "CMake Error" not in msg and "ninja:" not in msg,msg
        return msg
    receipt=root/"product.txt";build(receipt)
    product=Path(receipt.read_text().strip())
    assert subprocess.run([str(product)],cwd=root).returncode==42
    records=read_records(log)
    expected=[]
    for phase in PHASES:
        expected.extend([(phase,"dependency"),(phase,"home")])
        if phase=="pre-build":expected.append((phase,"home"))
    assert [(r[0],r[1]) for r in records]==expected,records
    for r in records:
        phase,name,owner,version,builddir,host,triple,target,system,targets,jobs,clang,opt,metadata,ancestors,artifacts,single=r
        assert Path(owner).resolve()==(root if name=="home" else dep),r
        assert version=="1.0.0" and jobs=="2" and targets=="app" and host==triple==target and system and clang and opt,r
        assert Path(builddir).is_dir(),r
        assert json.loads(metadata)["name"]==name,r
        chain=json.loads(ancestors);assert chain[0]=="earlier ancestor" and Path(chain[-2]).resolve()==root and Path(chain[-1]).resolve()==Path(owner),r
        outputs=json.loads(artifacts)
        if phase in ("post-link","post-build"):
            assert len(outputs)==1 and single==next(iter(outputs.values())) and Path(single).is_file(),r
        else:assert outputs=={} and single is None,r
    # A hook failure must stop the phase pipeline, preserve the earlier
    # successful product and never emit a misleading new success receipt.
    log.unlink();manifest(root,home,fail=True)
    failed=root/"failed-product.txt";build(failed,ok=False)
    assert not failed.exists() and product.is_file()
    assert all(r[0] in PHASES[:5] for r in read_records(log))
    print("Native hooks: all eight phases, dependency-first owners, repeated entries, exact empty/quoted/Unicode argv, cwd, environment, artifacts, and failing phase: PASS")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler",type=Path,required=True)
    p.add_argument("--runner",type=Path)
    args=p.parse_args();args.compiler=args.compiler.resolve()
    with tempfile.TemporaryDirectory(prefix="vyx native hooks ") as directory:verify(args,Path(directory).resolve())
