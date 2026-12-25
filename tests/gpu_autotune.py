"""Compile the native autotuner; optionally measure a real matching CUDA target."""
import argparse
import os
from pathlib import Path
import shutil
import tempfile
from gpu_foundation import ROOT,run

def verify(args,root):
    env=dict(os.environ,VYX_CLANG=str(args.clang),VYX_CMAKE=str(args.cmake),
             VYX_NINJA=str(args.ninja),VYX_STDLIB=str(ROOT/"stdlib"))
    sm=args.hardware or "sm_80"; ptx="87" if sm=="sm_120" else "70"
    ptxas=shutil.which("ptxas")
    if args.hardware: assert ptxas,"Matching CUBIN requires ptxas"
    gpu=root/"gpu";gpu.mkdir()
    shutil.copyfile(ROOT/"tests/gpu_attention.vyx",gpu/"kernel.vyx")
    cfg=f"""[project]
name = "gpu_tuning"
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
    (gpu/"Vyx.toml").write_text(cfg,encoding="utf-8")
    receipt=gpu/"artifact.txt"
    run([args.compiler,"build","-j2","-O2","--output-dir","dist","--artifact-file",receipt],gpu,env)
    artifact=Path(receipt.read_text().strip())
    host=root/"host";host.mkdir()
    shutil.copyfile(artifact,host/"gpu.ptx")
    if ptxas: shutil.copyfile(artifact.with_suffix(".cubin"),host/"gpu.cubin")
    shutil.copyfile(ROOT/"tests/cuda/tune_attention.vyx",host/"app.vyx")
    (host/"Vyx.toml").write_text("""[project]
name = "gpu_attention_tune"
default = "app"
[dependencies]
cuda = "std:cuda"
collections = "std:collections"
io = "std:io"
[targets.app]
sources = ["app.vyx"]
deps = ["cuda", "collections", "io"]
""",encoding="utf-8")
    receipt=host/"artifact.txt"
    run([args.compiler,"build","-j2","-O2","--artifact-file",receipt],host,env)
    if args.hardware:
        exe=Path(receipt.read_text().strip())
        log=run([exe],host,env,status=42)
        print(log,end="");(host/"hardware.log").write_text(log,encoding="utf-8")
        assert log.count("candidate_count=10 rejected=3")==2,log
        assert log.count("passed=true")==14 and log.count("passed=false")==6,log
        assert log.count("status=-6 nonfinite=64")==2 and log.count("status=-3 nonfinite=0")==2 and log.count("status=-6 nonfinite=0")==2,log
    print("Native CUDA autotuning compiled. Hardware:",args.hardware)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for arg in ("compiler","clang","cmake","ninja"): cli.add_argument("--"+arg,type=Path,required=True)
    cli.add_argument("--hardware",choices=("sm_80","sm_120"))
    cli.add_argument("--artifact-dir",type=Path)
    args=cli.parse_args()
    if args.artifact_dir:
        root=args.artifact_dir.resolve();root.mkdir(parents=True,exist_ok=False);verify(args,root)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx gpu tuning ") as x:verify(args,Path(x))
