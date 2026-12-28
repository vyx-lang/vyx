"""Real CPU/NVPTX Matrix/Vector method and fused Tensor Core regression.

Headless default compiles all kernels, validates PTX/optional CUBIN+SASS,
and runs CPU methods. --hardware explicitly runs the matching actual GPU.
"""
import argparse
import ctypes as C
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

from gpu_foundation import fp32, quantize

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
SOURCE=(HERE/"math_cuda_device.vyx").read_text(encoding="utf-8")
KERNELS=tuple(re.findall(r"\bfn\s+(\w+)\(",SOURCE))
FORMATS=("tf32","fp16","bf16","fp8_e4m3","fp8_e5m2","fp8_e4m3_e5m2","fp8_e5m2_e4m3")
PACKED=FORMATS[3:]


def run(argv,cwd,env,expect=0):
    r=subprocess.run([str(x) for x in argv],cwd=cwd,env=env,stdout=subprocess.PIPE,
                     stderr=subprocess.STDOUT,text=True,timeout=180)
    if expect is None:
        assert r.returncode!=0,(argv,r.returncode,r.stdout)
    else:
        assert r.returncode==expect,(argv,r.returncode,r.stdout)
    return r.stdout


def project(path,source,kernels,arch,ptx,math_lib=True,assembler=None):
    path.mkdir(parents=True,exist_ok=True)
    (path/"main.vyx").write_text(source,encoding="utf-8")
    dep='[dependencies]\nmath="std:math"\n' if math_lib else ''
    targetdeps='deps=["math"]\n' if math_lib else ''
    assembly=f'ptxas = {json.dumps(Path(assembler).as_posix())}\n' if assembler else ''
    (path/"Vyx.toml").write_text('[project]\nname="math_cuda_device"\ndefault="gpu"\n'+dep+
        '[targets.gpu]\nkind="nvptx"\nsources=["main.vyx"]\n'+targetdeps+
        f'kernels={json.dumps(list(kernels))}\n[platforms."nvptx64-nvidia-cuda"]\ncpu="{arch}"\n'
        f'toolchain_args=["--cuda-feature=+ptx{ptx}"]\n'+assembly,encoding="utf-8")


def device_build(args,path,env,level="-O2",expect=0):
    return run([args.compiler,"build",level,"-j1","--backend","gpu@nvptx64-nvidia-cuda",
                "--output-dir","dist"],path,env,expect)


def cpu(args,root,env):
    p=root/"cpu";p.mkdir()
    shutil.copyfile(HERE/"math_cuda_cpu.vyx",p/"main.vyx")
    (p/"Vyx.toml").write_text('[project]\nname="math_cuda_cpu"\ndefault="app"\n[dependencies]\nmath="std:math"\n'
       '[targets.app]\nkind="exe"\nsources=["main.vyx"]\ndeps=["math"]\n',encoding="utf-8")
    for opt in ("-O0","-O2"):
        out=run([args.compiler,"run",opt,"-j1","-q"],p,env)
        assert out.strip()=="Matrix/Vector CPU PASS",out
        print(opt,out.strip(),flush=True)
    neg=root/"abs-min";neg.mkdir()
    (neg/"Vyx.toml").write_text((p/"Vyx.toml").read_text(encoding="utf-8"),encoding="utf-8")
    (neg/"main.vyx").write_text('module math_cuda_cpu;use std.math;fn main()->i32{let v=Vector<i32,1>::from([-2147483648i32]);let a=v.abs();return 0;}\n',encoding="utf-8")
    out=run([args.compiler,"build","-O0","-j1","-q"],neg,env);artifact=Path(out.strip().splitlines()[-1])
    if not artifact.is_absolute():artifact=neg/artifact
    run([artifact],neg,env,expect=None)
    print("signed absolute minimum traps rather than wrapping",flush=True)


def fp8_decode(code,fmt):
    mb,bias=(3,7) if fmt=="e4m3" else (2,15)
    exponent=(code & 127)>>mb;mant=code&((1<<mb)-1);sign=-1.0 if code&128 else 1.0
    if fmt=="e4m3" and exponent==15 and mant==7:return math.nan
    if fmt=="e5m2" and exponent==31:return math.nan if mant else sign*math.inf
    return sign*math.ldexp(mant/(1<<mb),1-bias) if exponent==0 else sign*math.ldexp(1+mant/(1<<mb),exponent-bias)


def fp8_encode(x,fmt):
    values=[(abs(x-fp8_decode(i,fmt)),i&1,i) for i in range(256) if math.isfinite(fp8_decode(i,fmt))]
    return min(values)[2]


def formats(mode):
    if mode in ("tf32","fp16","bf16"):return mode,mode
    names=mode.removeprefix("fp8_").split("_")
    return names[0],names[-1]


def q(x,mode):
    return fp8_decode(fp8_encode(x,mode),mode) if mode in ("e4m3","e5m2") else quantize(x,mode)


class Driver:
    def __init__(self):
        self.lib=C.WinDLL("nvcuda.dll") if os.name=="nt" else C.CDLL("libcuda.so.1")
        self.context=C.c_void_p();dev=C.c_int();self.allocs=[]
        self.call("cuInit",C.c_uint(0))
        self.call("cuDeviceGet",C.byref(dev),C.c_int(0))
        name=C.create_string_buffer(256);self.call("cuDeviceGetName",name,C.c_int(len(name)),dev)
        major=C.c_int();minor=C.c_int()
        self.call("cuDeviceGetAttribute",C.byref(major),C.c_int(75),dev)
        self.call("cuDeviceGetAttribute",C.byref(minor),C.c_int(76),dev)
        self.sm=f"sm_{major.value}{minor.value}";self.name=name.value.decode(errors="replace")
        self.call("cuCtxCreate_v2",C.byref(self.context),C.c_uint(0),dev)
    def call(self,name,*args):
        result=getattr(self.lib,name)(*args)
        if result!=0:raise RuntimeError(f"{name}: CUDA error {result}")
    def module(self,path):
        image=C.create_string_buffer(path.read_bytes());mod=C.c_void_p()
        self.call("cuModuleLoadData",C.byref(mod),C.cast(image,C.c_void_p));return mod
    def upload(self,data):
        raw=C.create_string_buffer(data);ptr=C.c_uint64()
        self.call("cuMemAlloc_v2",C.byref(ptr),C.c_size_t(len(data)))
        self.allocs.append(ptr);self.call("cuMemcpyHtoD_v2",ptr,C.cast(raw,C.c_void_p),C.c_size_t(len(data)))
        return ptr.value
    def download(self,ptr,n):
        buf=C.create_string_buffer(n);self.call("cuMemcpyDtoH_v2",C.cast(buf,C.c_void_p),C.c_uint64(ptr),C.c_size_t(n))
        return buf.raw
    def launch(self,mod,name,pointers,grid=2,block=128):
        fn=C.c_void_p();self.call("cuModuleGetFunction",C.byref(fn),mod,C.c_char_p(name.encode()))
        vals=[C.c_uint64(v) for v in pointers];params=(C.c_void_p*len(vals))(*(C.cast(C.byref(v),C.c_void_p).value for v in vals))
        self.call("cuLaunchKernel",fn,C.c_uint(grid),C.c_uint(1),C.c_uint(1),
                  C.c_uint(block),C.c_uint(1),C.c_uint(1),C.c_uint(0),C.c_void_p(),
                  C.cast(params,C.c_void_p),C.c_void_p())
        self.call("cuCtxSynchronize")
    def release(self):
        for pointer in reversed(self.allocs):self.call("cuMemFree_v2",pointer)
        self.allocs.clear()
    def close(self):
        self.release();self.call("cuCtxDestroy_v2",self.context)


class Guarded:
    PAD=bytes(range(64))
    def __init__(self,driver,values,dtype="f",output=False):
        self.driver=driver;self.dtype=dtype;self.n=len(values)
        self.interior=struct.pack("<"+dtype*self.n,*values)
        self.full=self.PAD+self.interior+self.PAD
        self.base=driver.upload(self.full);self.ptr=self.base+len(self.PAD);self.output=output
    def read(self):
        raw=self.driver.download(self.base,len(self.full))
        assert raw[:64]==self.PAD and raw[-64:]==self.PAD,"guard bytes changed"
        body=raw[64:-64]
        if not self.output:assert body==self.interior,"read-only input was changed"
        return list(struct.unpack("<"+self.dtype*self.n,body))


def compare(actual,reference,atol=0.0002,rtol=0.0002):
    assert len(actual)==len(reference)
    error=0.0
    for a,r in zip(actual,reference):
        assert math.isfinite(a) and abs(a-r)<=atol+rtol*abs(r),(a,r,atol,rtol)
        error=max(error,abs(a-r))
    return error


def gpu_mma(driver,mod):
    report={}
    for mode in (*FORMATS,*[m+"_packed" for m in PACKED],"batch"):
        packed=mode.endswith("_packed");base=mode.removesuffix("_packed");batch=2 if mode=="batch" else 1
        fa,fb=formats("fp16" if mode=="batch" else base)
        M,K,N=17,35,13
        # Fractional inputs are not all FP8 representable. The oracle rounds
        # the two multiplicands independently of the device, then adds C.
        a=[fp32((((i*19)%53)-26)*0.071) for i in range(batch*M*K)]
        b=[fp32((((i*11)%47)-23)*0.063) for i in range(batch*K*N)]
        c=[fp32(((i*7)%19-9)*1.25+0.125) for i in range(batch*M*N)]
        qa=[q(v,fa) for v in a];qb=[q(v,fb) for v in b]
        ref=[c[h*M*N+i*N+j]+sum(qa[h*M*K+i*K+k]*qb[h*K*N+k*N+j] for k in range(K))
             for h in range(batch) for i in range(M) for j in range(N)]
        aa=Guarded(driver,[fp8_encode(v,fa) for v in a] if packed else a,"B" if packed else "f")
        bb=Guarded(driver,[fp8_encode(v,fb) for v in b] if packed else b,"B" if packed else "f")
        cc=Guarded(driver,c);dd=Guarded(driver,[math.nan]*len(c),output=True)
        driver.launch(mod,"fused_"+mode,[dd.ptr,aa.ptr,bb.ptr,cc.ptr],grid=batch+1)
        actual=dd.read();error=compare(actual,ref);aa.read();bb.read();cc.read()
        fp32_reference=[c[h*M*N+i*N+j]+sum(a[h*M*K+i*K+k]*b[h*K*N+k*N+j] for k in range(K))
                        for h in range(batch) for i in range(M) for j in range(N)]
        loss=max(abs(v-r) for v,r in zip(actual,fp32_reference))
        report[mode]={"max_abs":error,"quantized_vs_full_fp32_max_abs":loss,"atol":0.0002,"rtol":0.0002,"elements":len(actual),"values":actual}
        if mode=="batch":
            # The raw batch intrinsic permits exactly overlapping C and D.
            # Standard wrapper &mut/& borrows intentionally forbid aliasing.
            inplace=Guarded(driver,c,output=True)
            driver.launch(mod,"fused_batch",[inplace.ptr,aa.ptr,bb.ptr,inplace.ptr],grid=batch+1)
            actual_inplace=inplace.read();compare(actual_inplace,ref)
            assert struct.pack("<"+"f"*len(actual),*actual)==struct.pack("<"+"f"*len(actual_inplace),*actual_inplace)
            aa.read();bb.read()
        driver.release()
    return report


def gpu_methods(driver,mod):
    # The third row is exactly zero to check the no-NaN normalize rule.
    a=[-3.,4.,0.,2.,-1.,5.,-2.,1.,0.,3.,0.,0.,0.,0.,0.]
    b=[float(i%7+1) for i in range(15)]
    aa,bb=Guarded(driver,a),Guarded(driver,b);rows=[a[i:i+5] for i in range(0,15,5)]
    refs={
        "add":[x+y for x,y in zip(a,b)],"abs":[abs(x) for x in a],
        "norm":[math.hypot(*row) for row in rows],"sum":[sum(row) for row in rows],
        "min":[min(row) for row in rows],"max":[max(row) for row in rows],
        "mean":[sum(row)/5 for row in rows],"dot":[sum(a[i+j]*b[i+j] for j in range(5)) for i in range(0,15,5)],
        "unit":[x/math.hypot(*row) if any(row) else 0.0 for row in rows for x in row],
        "trans":[a[i*5+j] for j in range(5) for i in range(3)],
        "sig":[1/(1+math.exp(-x)) for x in a],"silu":[x/(1+math.exp(-x)) for x in a],
        "gelu":[0.5*x*(1+math.tanh(math.sqrt(2/math.pi)*(x+0.044715*x*x*x))) for x in a],
    }
    gamma=[1.0,0.5,2.0,-1.0,1.25];beta=[0.0,0.25,-0.5,0.75,1.0]
    refs.update({"sub":[x-y for x,y in zip(a,b)],"mul":[x*y for x,y in zip(a,b)],
                 "div":[x/y for x,y in zip(a,b)],"rem":[math.fmod(x,y) for x,y in zip(a,b)],
                 "fma":[x*y+x for x,y in zip(a,b)],"relu":[max(x,0.0) for x in a],"sqrt":[math.sqrt(x) for x in b]})
    soft=[math.exp(x-max(row))/sum(math.exp(y-max(row)) for y in row) for row in rows for x in row]
    refs["soft"]=soft;refs["warpsoft"]=soft
    refs["layer"]=[(x-sum(row)/5)/math.sqrt(sum((y-sum(row)/5)**2 for y in row)/5+1e-5)*gamma[j]+beta[j]
                    for row in rows for j,x in enumerate(row)]
    refs["rms"]=[x/math.sqrt(sum(y*y for y in row)/5+1e-5)*gamma[j] for row in rows for j,x in enumerate(row)]
    gg,bbeta=Guarded(driver,gamma),Guarded(driver,beta)
    outputs={name:Guarded(driver,[math.nan]*len(ref),output=True) for name,ref in refs.items()}
    driver.launch(mod,"matrix_ops",[aa.ptr,bb.ptr,*[out.ptr for out in outputs.values()],gg.ptr,bbeta.ptr])
    gg.read();bbeta.read()
    report={}
    for name,out in outputs.items():
        actual=out.read();report[name]={"max_abs":compare(actual,refs[name]),"values":actual}
    aa.read();bb.read();driver.release()
    a=[float(i%11-5) for i in range(37)];b=[float(i%7-3) for i in range(37)]
    aa,bb=Guarded(driver,a),Guarded(driver,b)
    norm=math.hypot(*a);exp=[math.exp(x-max(a)) for x in a]
    refs={"vector_dot":[sum(x*y for x,y in zip(a,b))],"vector_sum":[sum(a)],"vector_norm":[norm],
          "vector_unit":[x/norm for x in a],"vector_softmax":[x/sum(exp) for x in exp]}
    outputs={name:Guarded(driver,[math.nan]*len(ref),output=True) for name,ref in refs.items()}
    driver.launch(mod,"vector_ops",[aa.ptr,bb.ptr,*[out.ptr for out in outputs.values()]])
    for name,out in outputs.items():
        actual=out.read();report[name]={"max_abs":compare(actual,refs[name]),"values":actual}
    aa.read();bb.read();driver.release()
    a=[float(i%7-3) for i in range(15)];v=[1.,2.,3.,4.,5.]
    aa,vv,oo=Guarded(driver,a),Guarded(driver,v),Guarded(driver,[math.nan]*3,output=True)
    driver.launch(mod,"matvec",[aa.ptr,vv.ptr,oo.ptr]);actual=oo.read()
    report["matvec"]={"max_abs":compare(actual,[sum(a[i+j]*v[j] for j in range(5)) for i in range(0,15,5)]),"values":actual}
    aa.read();vv.read();driver.release()
    u=[-1.,2.,3.];vv,uu,oo=Guarded(driver,v),Guarded(driver,u),Guarded(driver,[math.nan]*15,output=True)
    driver.launch(mod,"outer",[vv.ptr,uu.ptr,oo.ptr]);actual=oo.read()
    report["outer"]={"max_abs":compare(actual,[x*y for x in v for y in u]),"values":actual}
    vv.read();uu.read();driver.release()
    return report


LIB_UNARY=("sin","cos","tan","asin","acos","atan","sinh","cosh","tanh","asinh","acosh","atanh","exp","exp2",
           "expm1","log","log2","log10","log1p","cbrt","floor","ceil","trunc","round")
LIB_BINARY=("atan2","pow","fmod","copysign")


def libdevice_file(env,assembler):
    candidates=[]
    if env.get("VYX_CUDA_LIBDEVICE"):candidates.append(Path(env["VYX_CUDA_LIBDEVICE"]))
    for name in ("CUDA_PATH","CUDA_HOME"):
        if env.get(name):candidates.append(Path(env[name])/"nvvm/libdevice/libdevice.10.bc")
    if assembler:candidates.append(Path(assembler).resolve().parent.parent/"nvvm/libdevice/libdevice.10.bc")
    candidates.append(Path("/usr/local/cuda/nvvm/libdevice/libdevice.10.bc"))
    return next((p for p in candidates if p.is_file()),None)


def gpu_libdevice(driver,mod):
    x=[0.125,0.25,0.5,0.75,0.875];y=[1.0,1.25,2.0,3.0,4.0];z=[-2.5,-1.5,-0.5,0.5,2.5]
    report={}
    for typ,dtype,atol,rtol in (("f32","f",2e-6,2e-6),("f64","d",1e-12,1e-12)):
        a,b,c=(Guarded(driver,v,dtype) for v in (x,y,z));refs={}
        for name in LIB_UNARY:
            inputs=y if name=="acosh" else z if name in ("cbrt","floor","ceil","trunc","round") else x
            fn=(lambda v:math.copysign(math.floor(abs(v)+0.5),v)) if name=="round" else getattr(math,name)
            refs[name]=[fn(v) for v in inputs]
        for name in LIB_BINARY:
            lhs=x if name=="pow" else z;rhs=x if name=="copysign" else y
            refs[name]=[getattr(math,name)(u,v) for u,v in zip(lhs,rhs)]
        outputs={name:Guarded(driver,[math.nan]*5,dtype,output=True) for name in refs}
        driver.launch(mod,"libm_"+typ,[a.ptr,b.ptr,c.ptr,*[out.ptr for out in outputs.values()]])
        for name,out in outputs.items():
            values=out.read();report[typ+"."+name]={"max_abs":compare(values,refs[name],atol,rtol),"values":values,"dtype":dtype,"atol":atol,"rtol":rtol}
        a.read();b.read();c.read();driver.release()
    return report


def verify_libdevice(args,root,env,assembler,objdump):
    path=libdevice_file(env,assembler)
    if not path:
        assert not args.libdevice,"requested libdevice bitcode/toolkit not present"
        print("Optional CUDA libdevice math skipped (toolkit bitcode absent); normal Matrix/Vector/MMA still verified",flush=True)
        return
    print("CUDA libdevice actual file:",path,flush=True)
    source=(HERE/"math_cuda_libdevice.vyx").read_text(encoding="utf-8")
    for level in ("-O0","-O2"):
        p=root/("libdevice"+level);project(p,source,("libm_f32","libm_f64"),args.arch,args.ptx,True,assembler)
        out=device_build(args,p,env,level);print(out,end="")
        ptx=p/"dist/nvptx64-nvidia-cuda/gpu/gpu.ptx";text=ptx.read_text()
        assert not re.search(r"\.extern\s+\.func[^\n]*\b__nv_\w+",text),"unresolved device scalar math"
        assert ".entry libm_f32(" in text and ".entry libm_f64(" in text,text[:2000]
        cubin=ptx.with_suffix(".cubin")
        if assembler and objdump:
            sass=run([objdump,"--dump-sass",cubin],p,env);(p/"kernel.sass.txt").write_text(sass,encoding="utf-8")
        if args.hardware:
            driver=Driver();results={}
            try:
                assert driver.sm==args.arch,(driver.sm,args.arch)
                for image in (ptx,cubin):
                    mod=driver.module(image)
                    try:results[image.suffix]=gpu_libdevice(driver,mod)
                    finally:driver.release();driver.call("cuModuleUnload",mod)
                    print(level,image.suffix,"libdevice maximum errors",{
                        typ:max(v["max_abs"] for k,v in results[image.suffix].items() if k.startswith(typ))
                        for typ in ("f32","f64")},flush=True)
                for name,entry in results[".ptx"].items():
                    values=entry["values"];other=results[".cubin"][name]["values"];fmt="<"+entry["dtype"]*len(values)
                    assert struct.pack(fmt,*values)==struct.pack(fmt,*other),name
                (p/"hardware-libdevice.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
                print(level,"all 56 native libdevice operators (f32 Vector/f64 Matrix) CPU oracle and PTX/CUBIN bit patterns PASS",flush=True)
            finally:driver.close()
    invalid=dict(env,VYX_CUDA_LIBDEVICE=str(root/"nonexistent-libdevice.bc"))
    p=root/"missing-libdevice";project(p,source,("libm_f32","libm_f64"),args.arch,args.ptx,True,assembler)
    out=device_build(args,p,invalid,expect=None);assert "CUDA libdevice bitcode not found" in out,out
    print("Invalid explicit libdevice rejected before link",flush=True)

def verify(args,root):
    env=dict(os.environ,VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1",VYX_COLOR="never",VYX_CLANG=str(args.clang))
    env.setdefault("VYX_STDLIB",str(ROOT/"stdlib"))
    cpu(args,root,env)
    assembler=os.environ.get("VYX_TEST_PTXAS") or shutil.which("ptxas")
    objdump=shutil.which("cuobjdump")
    supported=run([args.clang,"--target=nvptx64-nvidia-cuda","--print-supported-cpus"],root,env)
    if not re.search(r"\b"+re.escape(args.arch)+r"\b",supported):
        assert not args.hardware,"hardware arch not supported by the configured Clang"
        print("CUDA device tests skipped: configured Clang does not support",args.arch,flush=True);return
    if assembler and args.arch not in run([assembler,"--help"],root,env):
        assert not args.hardware,"ptxas does not support hardware arch"
        assembler=None
    if args.hardware:assert assembler and objdump,"hardware requires matching offline assembler/disassembler"
    arch=args.arch;ptx=args.ptx
    p=root/(arch+("-O0" if args.core_opt=="0" else ""));project(p,SOURCE,KERNELS,arch,ptx,assembler=assembler)
    print(device_build(args,p,env,"-O"+args.core_opt),end="")
    artifact=p/"dist/nvptx64-nvidia-cuda/gpu/gpu.ptx";text=artifact.read_text()
    for k in KERNELS:assert re.search(rf"\.entry\s+{k}\(",text),k
    for op in ("m16n8k8.row.col.f32.tf32.tf32.f32","m16n8k16.row.col.f32.f16.f16.f32","m16n8k16.row.col.f32.bf16.bf16.f32",
               "m16n8k32.row.col.f32.e4m3.e4m3.f32","m16n8k32.row.col.f32.e5m2.e5m2.f32",
               "m16n8k32.row.col.f32.e4m3.e5m2.f32","m16n8k32.row.col.f32.e5m2.e4m3.f32"):
        assert "mma.sync.aligned."+op in text,op
    assert not re.search(r"\.extern\s+\.func[^\n]*\b(?:sinf?|cosf?|rt_panic)\b",text),"unreachable host imports survived"
    cubin=artifact.with_suffix(".cubin")
    if assembler and objdump:
        sass=run([objdump,"--dump-sass",cubin],p,env);(p/"kernel.sass.txt").write_text(sass,encoding="utf-8")
        assert "HMMA" in sass or "QMMA" in sass
    print("GPU PTX/optional CUBIN: all fused MMA formats and typed Matrix/Vector methods",flush=True)
    if args.hardware:
        driver=Driver()
        try:
            assert driver.sm==arch,(driver.sm,arch)
            print("CUDA hardware",driver.name,driver.sm,flush=True)
            results={}
            for image in (artifact,cubin):
                mod=driver.module(image)
                try:results[image.suffix]={"mma":gpu_mma(driver,mod),"methods":gpu_methods(driver,mod)}
                finally:driver.release();driver.call("cuModuleUnload",mod)
                print(image.suffix,"MMA errors",{k:v["max_abs"] for k,v in results[image.suffix]["mma"].items()},flush=True)
                print(image.suffix,"method errors",{k:v["max_abs"] for k,v in results[image.suffix]["methods"].items()},flush=True)
            for category in ("mma","methods"):
                for name,entry in results[".ptx"][category].items():
                    data=results[".cubin"][category][name]["values"]
                    assert struct.pack("<"+"f"*len(data),*entry["values"])==struct.pack("<"+"f"*len(data),*data),(category,name)
            (p/"hardware-results.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
            print("PTX JIT and matching CUBIN bit-for-bit numeric equality; input/output guards intact",flush=True)
        finally:driver.close()
    cases=(
      ("sm_75","70","fn bad(o:*matrix<f32,2,3>,a:*matrix<f32,2,4>,b:*matrix<f32,4,3>,c:*matrix<f32,2,3>)->void{mma_tf32_into(o,a,b,c);}","sm_80"),
      ("sm_80","84","fn bad(o:*matrix<f32,2,3>,a:*matrix<f32,2,4>,b:*matrix<f32,4,3>,c:*matrix<f32,2,3>)->void{mma_fp8_e4m3_into(o,a,b,c);}","sm_89"),
      (arch,ptx,"fn bad(o:*matrix<f32,2,3>,a:*matrix<f32,2,4>,b:*matrix<f32,4,3>,c:*matrix<f32,2,2>)->void{mma_fp16_into(o,a,b,c);}","expected"),
      (arch,ptx,"fn bad(o:*matrix<f32,2,3>,a:*matrix<f32,2,4>,b:*matrix<f32,4,3>,c:*matrix<i32,2,3>)->void{mma_fp16_into(o,a,b,c);}","expected"),
    )
    for index,(sm,ver,code,message) in enumerate(cases):
        neg=root/f"negative-{index}";project(neg,'module diag;export "C" {'+code+'}',("bad",),sm,ver,False)
        out=device_build(args,neg,env,expect=None);assert message in out,(message,out)
    print("MMA bad architecture, shape and dtype rejected",flush=True)
    base=root/"sm80-mma"
    base_names=("mma_tf32_sm80","mma_fp16_sm80","mma_bf16_sm80")
    base_code='module sm80proof;export "C"{'+''.join(
        'fn '+name+'(o:*matrix<f32,17,13>,a:*matrix<f32,17,19>,b:*matrix<f32,19,13>,c:*matrix<f32,17,13>)->void{mma_'+mode+'_into(o,a,b,c);}'
        for name,mode in zip(base_names,("tf32","fp16","bf16")))+'}'
    base_asm=assembler if assembler and "sm_80" in run([assembler,"--help"],root,env) else None
    project(base,base_code,base_names,"sm_80","70",False,base_asm);device_build(args,base,env)
    base_ptx=(base/"dist/nvptx64-nvidia-cuda/gpu/gpu.ptx").read_text()
    for op in ("tf32.tf32","f16.f16","bf16.bf16"):assert op in base_ptx,op
    print("SM80/PTX7 offline fused TF32/FP16/BF16"+(" + matching CUBIN" if base_asm else "")+" PASS",flush=True)
    # Reachable host-only extern must still fail to assemble; pruning is not
    # a workaround that erases needed functions or ignores ptxas diagnosis.
    if assembler:
        neg=root/"reachable-extern"
        project(neg,'module diag;extern "C"{fn vx_unknown_device(x:f32)->f32;}export "C"{fn bad(o:*f32,x:*f32)->void{o[0]=vx_unknown_device(x[0]);}}',("bad",),arch,ptx,False,assembler)
        out=device_build(args,neg,env,expect=None);assert "Unresolved extern" in out or "undefined" in out.lower(),out
        print("Reachable unknown external function correctly rejected by assembler",flush=True)
    verify_libdevice(args,root,env,assembler,objdump)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--compiler",type=Path,required=True);p.add_argument("--clang",type=Path,required=True)
    p.add_argument("--core-opt",choices=("0","2"),default="2");p.add_argument("--arch",default="sm_89");p.add_argument("--ptx",default="84");p.add_argument("--hardware",action="store_true");p.add_argument("--libdevice",action="store_true");p.add_argument("--artifact-dir",type=Path)
    args=p.parse_args();args.compiler=args.compiler.resolve();args.clang=args.clang.resolve()
    if args.artifact_dir:
        root=args.artifact_dir.resolve();root.mkdir(parents=True,exist_ok=False);verify(args,root)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx-math-cuda-") as tmp:verify(args,Path(tmp))