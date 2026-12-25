"""Architecture-specific CUDA instructions. Always offline; --hardware adds SM120 TMA."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(cmd, cwd, env, status=0):
    p = subprocess.run([str(x) for x in cmd], cwd=cwd, env=env, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
    assert p.returncode == status, (cmd, p.returncode, p.stdout)
    return p.stdout


def project(work, source, arch, kernels, assembler=None):
    work.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "tests/cuda" / source, work / "kernel.vyx")
    asm = f'ptxas = {json.dumps(str(assembler))}\n' if assembler else ""
    (work / "Vyx.toml").write_text(f'''[project]
name = "arch"
default = "gpu"
[targets.gpu]
kind = "nvptx"
sources = ["kernel.vyx"]
kernels = {list(kernels)!r}
[platforms."nvptx64-nvidia-cuda"]
cpu = "{arch}"
toolchain_args = ["--cuda-feature=+ptx87"]
{asm}
'''.replace("'", '"'), encoding="utf-8")


def native_host(args, work, artifact, env):
    native = work / "native-host"
    native.mkdir()
    shutil.copyfile(ROOT / "tests/cuda/arch_tma_host.vyx",native/"app.vyx")
    shutil.copyfile(artifact,native/"gpu.ptx")
    shutil.copyfile(artifact.with_suffix(".cubin"),native/"gpu.cubin")
    config = '''[project]
name = "tma_native"
default = "app"
[dependencies]
cuda = "std:cuda"
collections = "std:collections"
io = "std:io"
[targets.app]
sources = ["app.vyx"]
deps = ["cuda", "collections", "io"]
'''
    (native/"Vyx.toml").write_text(config,encoding="utf-8")
    receipt=native/"receipt.txt"
    run([args.compiler,"build","-j2","-O2","--artifact-file",receipt],native,env)
    if args.hardware:
        run([Path(receipt.read_text().strip())],native,env,status=42)
        result="Pure Vyx native TensorMap PTX+CUBIN: 32 exact outputs and 8 tail guards per image, source unchanged; dtype and out-of-allocation layout rejected"
        print(result)
        (native/"hardware.log").write_text(result+"\n",encoding="utf-8")
    negative=native/"negative"
    negative.mkdir()
    (negative/"Vyx.toml").write_text(config,encoding="utf-8")
    (negative/"app.vyx").write_text('''module app;
use std.cuda;
use std.collections;
fn bad(dims:&Vec<u64>,strides:&Vec<u64>,tile:&Vec<u32>,step:&Vec<u32>)->Result<KernelArg,CudaError> {
    let d=Device::open(0)?;
    let a=d.allocate::<u32>(32)?;
    let map=a.tensor_map(TensorMapType::U32,dims,strides,tile,step)?;
    a.free()?;
    return Ok(map.raw_device_arg());
}
fn main()->i32{return 42;}
''',encoding="utf-8")
    output=run([args.compiler,"build","-j2","-O2"],negative,env,status=1)
    assert "owner is borrowed" in output,output
    print("Vyx TensorMap source allocation lifetime enforced by compiler")
    (native/"negative.log").write_text(output,encoding="utf-8")



def verify(args, root):
    env = dict(os.environ, VYX_CLANG=str(args.clang), VYX_CMAKE=str(args.cmake),
               VYX_NINJA=str(args.ninja), VYX_STDLIB=str(ROOT / "stdlib"))
    supported = run([args.clang, "--target=nvptx64-nvidia-cuda", "--print-supported-cpus"], root, env)
    ptxas = shutil.which("ptxas")
    assembler_cpus = run([ptxas, "--help"], root, env) if ptxas else ""
    for arch, source, kernels, instructions, sass_op in (
        ("sm_90a", "arch_wgmma.vyx", ("wgmma_f16", "wgmma_bf16"),
         ("wgmma.mma_async.sync.aligned.m64n8k16.f32.f16.f16",
          "wgmma.mma_async.sync.aligned.m64n8k16.f32.bf16.bf16",
          "wgmma.fence", "wgmma.commit_group", "wgmma.wait_group"), "HGMMA"),
        ("sm_100a", "arch_tcgen05.vyx", ("tcgen05",),
         ("tcgen05.alloc", "tcgen05.mma", "tcgen05.commit", "tcgen05.ld",
          "tcgen05.st", "tcgen05.wait", "tcgen05.dealloc"), "UTCHMMA"),
        ("sm_120", "arch_tma.vyx", ("tma","rank_encodings"),
         ("cp.async.bulk.tensor.2d.shared::cluster.global.mbarrier::complete_tx::bytes",
          "cp.async.bulk.tensor.2d.global.shared::cta.bulk_group", "mbarrier.init",
          "mbarrier.arrive.expect_tx", "mbarrier.try_wait.parity", "fence.proxy.async",
          "cp.async.bulk.commit_group", "cp.async.bulk.wait_group"), "UTMA"),
    ):
        if not re.search(rf"\b{arch}\b", supported):
            print(f"{arch}: Clang does not support target; PTX/CUBIN build skipped")
            if args.hardware and arch=="sm_120": raise AssertionError("SM120 toolchain required")
            continue
        work=root/arch
        assembler = ptxas if re.search(rf"\b{arch}\b", assembler_cpus) else None
        project(work,source,arch,kernels,assembler=assembler)
        receipt=work/"receipt.txt"
        run([args.compiler,"build","-j2","-O2","--artifact-file",receipt,"--output-dir","dist"],work,env)
        artifact=Path(receipt.read_text().strip())
        text=artifact.read_text()
        assert f".target {arch}" in text
        for op in instructions: assert op in text, (arch,op)
        cubin=artifact.with_suffix(".cubin")
        if assembler:
            assert cubin.read_bytes()[:4]==b"\x7fELF"
            if shutil.which("cuobjdump"):
                sass=run(["cuobjdump","--dump-sass",cubin],work,env)
                (work/"kernel.sass.txt").write_text(sass,encoding="utf-8")
                assert sass_op in sass,(arch,sass_op)
        print(f"{arch}: actual PTX, CUBIN={cubin.exists()}, SASS verified when available")
        if not assembler: print(f"{arch}: ptxas unavailable or does not support target; CUBIN/SASS skipped")
        if arch=="sm_120":
            host=work/("tma_client.exe" if os.name=="nt" else "tma_client")
            libs=[] if os.name=="nt" else ["-ldl"]
            run([args.clang,"-std=c11","-Wall","-Wextra","-Werror","-O2","-I",artifact.parent,
                 "-I",ROOT/"runtime/cuda",ROOT/"tests/cuda/arch_tma.c",*libs,"-o",host],work,env)
            if args.hardware:
                print(run([host],work,env),end="")
                if cubin.exists(): print(run([host,cubin],work,env),end="")
            if cubin.exists(): native_host(args,work,artifact,env)
    for arch, source, kernels, diagnostic in (
        ("sm_90","arch_wgmma.vyx",("wgmma_f16","wgmma_bf16"),"WGMMA requires sm_90a"),
        ("sm_120","arch_wgmma.vyx",("wgmma_f16","wgmma_bf16"),"WGMMA requires sm_90a"),
        ("sm_120","arch_tcgen05.vyx",("tcgen05",),"tcgen05 requires architecture-specific"),
        ("sm_80","arch_tma.vyx",("tma","rank_encodings"),"GPU operation requires explicitly selected sm_90"),
    ):
        # Validate Vyx's source semantics even when the installed Clang cannot
        # configure this CPU. A 64-bit NVPTX frontend does not need the LLVM
        # code generator to reject an architecture-specific instruction.
        # The normal project-build negative test still runs where possible.
        semantic_env = dict(env, VYX_TARGET_TRIPLE="nvptx64-nvidia-cuda",
            VYX_TARGET_LAYOUT="64,8,1,2,4,8,4,8,0",
            VYX_TARGET_FLAGS=json.dumps(["--target=nvptx64-nvidia-cuda",
                f"-march={arch}", "--cuda-feature=+ptx87"]))
        output=run([args.compiler,ROOT/"tests/cuda"/source,"--emit=mir","--jobs","1"],root,semantic_env,status=1)
        assert diagnostic in output, output
        if not re.search(rf"\b{arch}\b", supported):
            print(f"{arch}/{source}: Vyx MIR rejection verified; project test skipped (Clang lacks CPU)")
            continue
        work=root/f"invalid-{arch}-{source}"
        project(work,source,arch,kernels)
        output=run([args.compiler,"build","-j2"],work,env,status=1)
        assert diagnostic in output, output
    print("Architecture diagnostics verified; true WGMMA/tcgen execution requires compatible hardware.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("compiler","clang","cmake","ninja"):
        parser.add_argument("--"+name,required=True,type=Path)
    parser.add_argument("--hardware",action="store_true")
    parser.add_argument("--artifact-dir",type=Path)
    args=parser.parse_args()
    if args.artifact_dir:
        root=args.artifact_dir.resolve();root.mkdir(parents=True,exist_ok=False)
        verify(args,root)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx gpu arch ") as p:
            verify(args,Path(p))
