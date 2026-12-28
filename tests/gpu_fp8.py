"""Native E4M3/E5M2 GPU Tensor Core checks. No GPU execution unless --hardware."""
import argparse
import os
from pathlib import Path
import re
import shutil
import tempfile
from gpu_foundation import ROOT, project, run

KERNELS=("encode_e4m3","encode_e5m2","e4m3","e5m2","e4m3_e5m2","e5m2_e4m3",
         "e4m3_packed","e5m2_packed","e4m3_e5m2_packed","e5m2_e4m3_packed")

def verify(args,root):
    env=dict(os.environ,VYX_CLANG=str(args.clang),VYX_CMAKE=str(args.cmake),
             VYX_NINJA=str(args.ninja),VYX_STDLIB=str(ROOT/"stdlib"))
    code=(ROOT/"tests/gpu_fp8.vyx").read_text(encoding="utf-8")
    archs=[("sm_89","84"),("sm_120","87")]
    ptxas=os.environ.get("VYX_TEST_PTXAS") or shutil.which("ptxas")
    objdump=shutil.which("cuobjdump")
    help_text=run([ptxas,"--help"],root,env) if ptxas else ""
    supported=run([args.clang,"--target=nvptx64-nvidia-cuda","--print-supported-cpus"],root,env)
    hardware_sm=None; matched=False; paths=0
    for sm,ptx in archs:
        if not re.search(rf"\b{sm}\b",supported): continue
        work=root/sm
        assembler=ptxas if ptxas and sm in help_text else None
        project(work,code,KERNELS,sm,ptx,assembler)
        receipt=work/"artifact.txt"
        manifest=work/"artifacts.json"
        run([args.compiler,"build","-j2","-O2","--artifact-file",receipt,
             "--artifact-manifest",manifest,"--output-dir","dist"],work,env)
        artifact=Path(receipt.read_text().strip()); text=artifact.read_text()
        for k in KERNELS: assert re.search(rf"\.entry\s+{k}\(",text),k
        for a,b in (("e4m3","e4m3"),("e5m2","e5m2"),("e4m3","e5m2"),("e5m2","e4m3")):
            assert f"mma.sync.aligned.m16n8k32.row.col.f32.{a}.{b}.f32" in text,(a,b)
        for op in ("cvt.rn.satfinite.e4m3x2.f32","cvt.rn.satfinite.e5m2x2.f32","cvt.rn.f16x2.e4m3x2","cvt.rn.f16x2.e5m2x2"):
            assert op in text,op
        ir_paths=list((work/".vyx/build").rglob("gpu_foundation.bc.ll"))
        if not ir_paths: ir_paths=list((work/".vyx/build").rglob("*.bc.ll"))
        assert ir_paths
        found=False
        for path in ir_paths:
            ir=path.read_text()
            attrs=dict(re.findall(r"^attributes #(\d+) = \{([^}]+)\}",ir,re.MULTILINE))
            calls=[line for line in ir.splitlines() if "call " in line and "asm sideeffect" in line and "mma.sync.aligned.m16n8k32" in line]
            if not calls:continue
            found=True
            for line in calls:
                group=re.search(r"#(\d+)(?:\s|$)",line)
                assert group and "convergent" in attrs[group[1]],line
        assert found
        cubin=artifact.with_suffix(".cubin")
        if assembler and objdump:
            sass=run([objdump,"--dump-sass",cubin],work,env)
            (work/"kernel.sass.txt").write_text(sass,encoding="utf-8")
            assert ("QMMA" in sass or "HMMA" in sass) and "E4M3" in sass and "E5M2" in sass
        print(f"{sm}: {len(KERNELS)} kernels; four mixed FP8 MMA forms, hardware conversion, convergence" + (" and CUBIN" if assembler else ""))
        host=work/("fp8-oracle.exe" if os.name=="nt" else "fp8-oracle")
        libs=[] if os.name=="nt" else ["-ldl","-lm"]
        run([args.clang,"-std=c11","-O2","-Wall","-Wextra","-Werror","-I",artifact.parent,
             ROOT/"tests/cuda/fp8.c",*libs,"-o",host],work,env)
        if args.hardware and (hardware_sm is None or sm==f"sm_{hardware_sm}"):
            out=run([host],work,env)
            print(out,end=""); (work/"hardware-ptx.log").write_text(out,encoding="utf-8"); paths+=1
            m=re.search(r"\bsm=(\d+)\b",out); assert m,out; hardware_sm=m[1]
            if sm==f"sm_{hardware_sm}" and assembler:
                out2=run([host,cubin],work,env)
                print(out2,end=""); (work/"hardware-cubin.log").write_text(out2,encoding="utf-8"); paths+=1
                assert out.splitlines()[1:]==out2.splitlines()[1:]; matched=True
    if args.hardware:
        assert paths, "no FP8 device test executed"
        if not matched: print(f"No offline CUBIN for actual SM {hardware_sm}; PTX only")
    negative=root/"diagnostic"
    cases=(
       ("sm_80","84","fn bad(o:*matrix<f32,16,8>,a:*matrix<f32,16,32>,b:*matrix<f32,32,8>)->void{matmul_fp8_e4m3_into(o,a,b);}","sm_89"),
       ("sm_89","83","fn bad(o:*matrix<f32,16,8>,a:*matrix<f32,16,32>,b:*matrix<f32,32,8>)->void{matmul_fp8_e4m3_into(o,a,b);}","+ptx84"),
       ("sm_89","84","fn bad(o:*matrix<f32,16,8>,a:*matrix<f32,16,32>,b:*matrix<f32,32,8>)->void{matmul_fp8_e4m3_packed_into(o,a,b);}","u8 encoded"),
    )
    for sm,ptx,src,expected in cases:
        project(negative,'module diag; export "C" {'+src+'}',["bad"],sm,ptx)
        output=run([args.compiler,"build","-j2"],negative,env,status=1)
        assert expected in output,output
    print("FP8 target/PTX/packed dtype diagnostics passed. Hardware:",args.hardware)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("compiler","clang","cmake","ninja"):p.add_argument("--"+arg,type=Path,required=True)
    p.add_argument("--hardware",action="store_true")
    p.add_argument("--artifact-dir",type=Path)
    args=p.parse_args()
    if args.artifact_dir:
        root=args.artifact_dir.resolve();root.mkdir(parents=True,exist_ok=False);verify(args,root)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx fp8 ") as tmp:verify(args,Path(tmp))
