"""Native FlashAttention and CP.ASYNC ring tests (hardware is opt-in)."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]


def run(args,cwd,env):
    p=subprocess.run([str(a) for a in args],cwd=cwd,env=env,text=True,
                     stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180)
    assert p.returncode==0,(args,p.returncode,p.stdout)
    return p.stdout


def verify(args,work):
    env=dict(os.environ,VYX_CLANG=str(args.clang),VYX_CMAKE=str(args.cmake),
             VYX_NINJA=str(args.ninja),VYX_STDLIB=str(ROOT/"stdlib"))
    ptxas=shutil.which("ptxas")
    use_sm120="sm_120" in run([args.clang,"--target=nvptx64-nvidia-cuda","--print-supported-cpus"],work,env)
    for sm,ptx in [("sm_80","70")]+([("sm_120","87")] if use_sm120 else []):
        wd=work/sm
        wd.mkdir()
        shutil.copyfile(ROOT/"tests/gpu_attention.vyx",wd/"kernel.vyx")
        cfg=f"""[project]
name = "gpu_attention"
default = "gpu"
[dependencies]
attn = "std:gpu_attention"
[targets.gpu]
kind = "nvptx"
sources = ["kernel.vyx"]
deps = ["attn"]
kernels = ["attention", "attention_tc", "attention_tc_staged"]
[platforms."nvptx64-nvidia-cuda"]
cpu = "{sm}"
toolchain_args = ["--cuda-feature=+ptx{ptx}"]
"""
        if ptxas: cfg+='ptxas = "ptxas"\n'
        (wd/"Vyx.toml").write_text(cfg,encoding="utf-8")
        run([args.compiler,"build","-j1","-O2","--output-dir","dist","--artifact-file","artifact.txt"],wd,env)
        art=Path((wd/"artifact.txt").read_text().strip())
        content=art.read_text()
        for op in ("cp.async.ca.shared.global","cp.async.commit_group",
                   "cp.async.wait_group","mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32","ex2.approx.f32","shfl.sync.bfly.b32","bar.warp.sync"):
            assert op in content,(sm,op)
        if ptxas:
            cubin=art.with_suffix(".cubin")
            assert cubin.read_bytes()[:4]==b"\x7fELF"
            dump=shutil.which("cuobjdump")
            if dump:
                sass=run([dump,"--dump-sass",cubin],wd,env)
                assert "LDGSTS" in sass and "DEPBAR" in sass and "HMMA.16816.F32" in sass
                (wd/"sass.txt").write_text(sass)
        exe=wd/("attention-oracle.exe" if os.name=="nt" else "attention-oracle")
        libs=[] if os.name=="nt" else ["-ldl","-lm"]
        run([args.clang,"-std=c11","-Wall","-Wextra","-Werror","-O2","-I",art.parent,
             ROOT/"tests/cuda/attention.c",*libs,"-o",exe],wd,env)
        tc=wd/("tensor-attention-oracle.exe" if os.name=="nt" else "tensor-attention-oracle")
        run([args.clang,"-std=c11","-Wall","-Wextra","-Werror","-O2","-I",art.parent,
             ROOT/"tests/cuda/tensor_attention.c",*libs,"-o",tc],wd,env)
        print(f"{sm} native CP.ASYNC + FP32/TC FlashAttention PTX/assembly verified")
        if args.hardware and sm==args.hardware:
            log=run([exe],wd,env)
            assert log.count("stage_bit_diff=0 status=0")==24
            print(log,end="")
            (wd/"ptx-hardware.log").write_text(log)
            if ptxas:
                log=run([exe,cubin],wd,env)
                assert log.count("stage_bit_diff=0 status=0")==24
                print(log,end="")
                (wd/"cubin-hardware.log").write_text(log)
            log=run([tc],wd,env)
            assert log.count("TC B")==32
            print(log,end="")
            (wd/"tc-ptx-hardware.log").write_text(log)
            if ptxas:
                log=run([tc,cubin],wd,env)
                assert log.count("TC B")==32
                print(log,end="")
                (wd/"tc-cubin-hardware.log").write_text(log)
    if args.hardware:
        assert (work/args.hardware/"ptx-hardware.log").is_file()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ("compiler","clang","cmake","ninja"):
        cli.add_argument("--"+name,type=Path,required=True)
    cli.add_argument("--hardware",choices=("sm_80","sm_120"),
                     help="Execute only the architecture matching the actual CUDA device")
    cli.add_argument("--artifact-dir",type=Path)
    args=cli.parse_args()
    if args.artifact_dir:
        path=args.artifact_dir.resolve()
        path.mkdir(parents=True,exist_ok=False)
        verify(args,path)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx-flash-attention ") as tmp:
            verify(args,Path(tmp))
