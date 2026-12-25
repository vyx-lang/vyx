"""Parallel compiler frontend: determinism, diagnostics, dual artifacts, timing."""
import argparse,hashlib,json,os,re,statistics,subprocess,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def digest(data):return hashlib.sha256(data).hexdigest()
def normalized_llvm(data):return re.sub(rb"^; ModuleID = '[^'\r\n]*'[\r\n]+",b"",data,count=1)
def run(compiler,items,cwd,env,status=0):
    cmd=[str(compiler),*map(str,items)]; t=time.perf_counter()
    p=subprocess.run(cmd,cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=240)
    dt=time.perf_counter()-t
    assert p.returncode==status,(cmd[:8],p.returncode,p.stderr.decode(errors="replace")[-5000:])
    return p,dt
def compiler_env(compiler,profile=False):
    env=dict(os.environ,VYX_COLOR="never",VYX_STDLIB=str(ROOT/"stdlib"),VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1")
    for key,file in (("VYX_RUNTIME","vyx_runtime.a"),("VYX_MLIR_LIBRARY","vyx_mlir.dll" if os.name=="nt" else "libvyx_mlir.so")):
        candidate=compiler.parent/file
        if candidate.exists():env[key]=str(candidate)
    if profile:env["VYX_COMPILER_PROFILE"]="1"
    else:env.pop("VYX_COMPILER_PROFILE",None)
    return env
def fixture(root,count,functions):
    parts=[]; source_dir=root/"source";source_dir.mkdir()
    for i in range(count):
        p=source_dir/f"part_{i:03d}.vyx"
        lines=["module parallel_frontend;","/* nested /* block */ comment */"]
        for j in range(functions):
            lines.append(f"pub fn f_{i}_{j}(x:i32)->i32 {{let z=x+{(i+j)%31}i32; if(z<0){{return z;}}return z;}}")
        if i==0:
            lines.extend(["pub fn char_value()->char{return '中';}","pub fn interpolated()->String{return \"value=${42}\";}",
                          "pub fn number_value()->u64{return 0x2au64+0b1u64+0o7u64;}",
                          "@[platform(android)] pub async fn async_value(x:i32)->i32{return x;}"])
        p.write_text("\n".join(lines)+"\n",encoding="utf-8");parts.append(p)
    dep1=source_dir/"dep1.vyx";dep2=source_dir/"dep2.vyx"
    dep1.write_text("module parallel_dep;pub fn dep1()->i32{return 20;}\n",encoding="utf-8")
    dep2.write_text("module parallel_dep;pub fn dep2()->i32{return 22;}\n",encoding="utf-8")
    top=source_dir/"main.vyx";top.write_text("module parallel_frontend;use parallel_dep;\nfn main()->i32{return dep1()+dep2();}\n",encoding="utf-8")
    return [top,*parts,"--module-source",dep1,"--module-source",dep2]
def verify(args,root):
    compiler=args.compiler.resolve();env=compiler_env(compiler,True)
    inputs=fixture(root,args.files,args.functions);result={}
    for n in (1,2,4):
        out=root/f"out-{n}.mlir"
        p,dt=run(compiler,[*inputs,"--jobs",n,"--emit=mlir","-o",out],root,env)
        result[n]=out.read_bytes();profile=p.stderr.decode(errors="replace")
        (root/f"profile-{n}.log").write_text(profile,encoding="utf-8")
        if n>1:
            match=re.search(rf"frontend_workers={n} actual_workers=(\d+) parallel_files=([1-9]\d*)",profile)
            assert match and 1<=int(match.group(1))<=n,profile
        print(f"frontend -j{n}: {dt:.4f}s mlir_sha256={digest(result[n])}")
    assert result[1]==result[2]==result[4]
    # Small input files may all finish on a single OS worker before the
    # others get scheduled; do not conflate a spawned thread with useful
    # participation. Separate sizeable lexical work proves real worker use.
    stress=[]
    comment='/* '+('lexical workload abcdefghijklmnopqrstuvwxyz 1234567890 '*6000)+' */\n'
    for i in range(12):
        item=root/f'lex-stress-{i}.vyx'
        item.write_text('module lex_stress;\n'+comment+f'pub fn value_{i}()->i32{{return {i};}}\n',encoding='utf-8')
        stress.append(item)
    stress_outputs=[]
    for n in (1,4):
        out=root/f'lex-stress-{n}.mlir'
        proc,_=run(compiler,[*stress,'--jobs',n,'--emit=mlir','-o',out],root,env)
        profile=proc.stderr.decode(errors='replace')
        if n>1:
            match=re.search(rf'frontend_workers={n} actual_workers=(\d+) parallel_files=([1-9]\d*)',profile)
            assert match and 2<=int(match.group(1))<=n,profile
            print(f'Large lexical workload: actual workers={match.group(1)}, files={match.group(2)}')
        stress_outputs.append(out.read_bytes())
    assert stress_outputs[0]==stress_outputs[1]
    solo=root/"standalone.vyi";llvm=root/"standalone.ll";dual=root/"dual.vyi";combined=root/"dual.ll"
    run(compiler,[*inputs,"--jobs",1,"--emit=vyi","-o",solo],root,env)
    run(compiler,[*inputs,"--jobs",1,"--emit=llvm","-o",llvm],root,env)
    run(compiler,[*inputs,"--jobs",4,"--emit=llvm","-o",combined,"--interface-file",dual],root,env)
    assert solo.read_bytes()==dual.read_bytes(),(solo,dual)
    assert normalized_llvm(llvm.read_bytes())==normalized_llvm(combined.read_bytes()),(llvm,combined)
    print("VYI plus LLVM single-frontend output equals separate publications")
    no_profile=compiler_env(compiler,False)
    a=root/"bad-a.vyx";b=root/"bad-b.vyx"
    a.write_text('module bad;fn a()->String{return "x ${1+ "broken\n;}\n',encoding="utf-8")
    b.write_text('module bad; /* unterminated',encoding="utf-8")
    for first,second in ((a,b),(b,a)):
        r1,_=run(compiler,[first,second,"--jobs",1,"--emit=mlir"],root,no_profile,1)
        r4,_=run(compiler,[first,second,"--jobs",4,"--emit=mlir"],root,no_profile,1)
        assert r1.stderr==r4.stderr,(r1.stderr,r4.stderr)
        assert first.name.encode() in r4.stderr,r4.stderr
    guard=root/"guard.vyi";guard.write_bytes(b"unchanged")
    run(compiler,[a,b,"--jobs",4,"--emit=llvm","-o",root/"bad.ll","--interface-file",guard],root,no_profile,1)
    assert guard.read_bytes()==b"unchanged"
    print("First lexical diagnostic and failed dual-output publication preserved")
    if args.benchmark:
        logs=[];backends=[("baseline",args.baseline.resolve(),None)] if args.baseline else []
        backends += [(f"new-j{n}",compiler,n) for n in (1,2,4)]
        for label,exe,n in backends:
            e=compiler_env(exe,True);values=[]
            for iteration in range(args.repeats):
                op=root/f"benchmark-{label}-{iteration}.mlir";opt=[] if n is None else ["--jobs",n]
                p,dt=run(exe,[*inputs,*opt,"--emit=mlir","-o",op],root,e);values.append(dt)
                (root/f"benchmark-{label}-{iteration}.log").write_bytes(p.stderr)
            record={"mode":label,"seconds":values,"median":statistics.median(values),"sha256":digest(op.read_bytes())}
            logs.append(record);print(json.dumps(record))
        (root/"benchmark.json").write_text(json.dumps(logs,indent=2))
    print("Parallel lexical frontend correctness verified")
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler",type=Path,required=True)
    parser.add_argument("--baseline",type=Path)
    parser.add_argument("--artifact-dir",type=Path)
    parser.add_argument("--files",type=int,default=8); parser.add_argument("--functions",type=int,default=8)
    parser.add_argument("--repeats",type=int,default=3);parser.add_argument("--benchmark",action="store_true")
    opts=parser.parse_args()
    if opts.artifact_dir:
        r=opts.artifact_dir.resolve();r.mkdir(exist_ok=False,parents=True);verify(opts,r)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx parallel frontend ") as tmp:verify(opts,Path(tmp))
