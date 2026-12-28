"""Check GPU lowering, architecture diagnostics, SASS and CPU references.

The default is intentionally headless: ptxas/cuobjdump are CPU-only and the
hardware client is compiled, never executed. Hardware requires --hardware.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
KERNELS = ("primitives", "shared_pair", "dynamic_pair", "tf32", "fp16", "bf16", "tf32_batch", "tf32_ragged_batch", "fp16_ragged_batch", "bf16_ragged_batch",
           "warp_softmax", "transpose37", "sum37", "max37", "add37", "sigmoid37", "silu37", "gelu37", "layer_norm37", "rms_norm37")


def run(command, cwd, env, status=0):
    r = subprocess.run([str(x) for x in command], cwd=cwd, env=env, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
    assert r.returncode == status, (command, r.returncode, r.stdout)
    return r.stdout


def fp32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def quantize(x, mode):
    if mode == "fp16":
        return struct.unpack("<e", struct.pack("<e", x))[0]
    bits = struct.unpack("<I", struct.pack("<f", x))[0]
    if mode == "tf32":  # round-nearest, ties away, exactly cvt.rna.tf32.f32
        bits = (bits + 0x1000) & ~0x1fff
    else:  # BF16 round-nearest, ties-even
        bits = (bits + 0x7fff + ((bits >> 16) & 1)) & ~0xffff
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def fragment_model():
    """Reconstruct the tiles from the ISA's distributed A/B/C lane fragments.

    Independent reference arithmetic and exact element ownership checks cover
    ragged M/N/K and two batches. This is a model, not device execution.
    """
    rng = random.Random(75421)
    cases = ((1, 1, 1), (17, 19, 13), (32, 16, 16), (7, 3, 5), (31, 33, 9))
    for mode in ("tf32", "fp16", "bf16"):
        tk = 8 if mode == "tf32" else 16
        packed = 1 if mode == "tf32" else 2
        for m, k, n in cases:
            for _batch in range(2):
                a = [[fp32(rng.uniform(-2, 2)) for _ in range(k)] for _ in range(m)]
                b = [[fp32(rng.uniform(-2, 2)) for _ in range(n)] for _ in range(k)]
                answer = {}
                for r0 in range(0, m, 16):
                    for c0 in range(0, n, 8):
                        tile = [[0.0] * 8 for _ in range(16)]
                        for k0 in range(0, k, tk):
                            aa, bb = {}, {}
                            for lane in range(32):
                                g, t = divmod(lane, 4)
                                for reg in range(4):
                                    r = g + (8 if reg & 1 else 0)
                                    for slot in range(packed):
                                        c = packed*t + slot + (tk//2 if reg >= 2 else 0)
                                        assert (r, c) not in aa
                                        aa[r, c] = quantize(a[r0+r][k0+c], mode) if r0+r < m and k0+c < k else 0.0
                                for reg in range(2):
                                    for slot in range(packed):
                                        r = packed*t + slot + (tk//2 if reg else 0)
                                        assert (r, g) not in bb
                                        bb[r, g] = quantize(b[k0+r][c0+g], mode) if k0+r < k and c0+g < n else 0.0
                            assert len(aa) == 16*tk and len(bb) == tk*8
                            for r in range(16):
                                for c in range(8):
                                    tile[r][c] += sum(aa[r, i]*bb[i, c] for i in range(tk))
                        for lane in range(32):
                            g, t = divmod(lane, 4)
                            for reg in range(4):
                                r, c = g + (8 if reg >= 2 else 0), 2*t + reg%2
                                if r0+r < m and c0+c < n:
                                    assert (r0+r, c0+c) not in answer
                                    answer[r0+r, c0+c] = tile[r][c]
                assert len(answer) == m*n
                for (r, c), value in answer.items():
                    ref = sum(quantize(a[r][i], mode)*quantize(b[i][c], mode) for i in range(k))
                    assert math.isclose(value, ref, rel_tol=1e-12, abs_tol=1e-12)
    print("Tensor Core CPU fragment model: 30 shape/mode/batch cases, exact coverage and reference arithmetic")


def project(root, source, kernels, sm="sm_80", ptx="70", assembler=None):
    root.mkdir(parents=True, exist_ok=True)
    (root / "kernels.vyx").write_text(source, encoding="utf-8")
    dependencies = '[dependencies]\ngpu_sdk = "std:gpu"\n' if "use std.gpu;" in source else ""
    target_dependencies = 'deps = ["gpu_sdk"]\n' if dependencies else ""
    assembly_settings = (f'ptxas = {json.dumps(Path(assembler).as_posix())}\nptxas_args = ["--generate-line-info"]\n'
                         if assembler else "")
    (root / "Vyx.toml").write_text(f'''[project]
name = "gpu_foundation"
default = "gpu"
{dependencies}
[targets.gpu]
kind = "nvptx"
sources = ["kernels.vyx"]
kernels = {list(kernels)!r}
{target_dependencies}
[platforms."nvptx64-nvidia-cuda"]
cpu = "{sm}"
toolchain_args = ["--cuda-feature=+ptx{ptx}"]
{assembly_settings}
'''.replace("'", '"'), encoding="utf-8")


def read_results(path):
    cases = {}
    for line in path.read_text(encoding="ascii").splitlines():
        name, dtype, count, tolerance, *values = line.split()
        assert name not in cases and dtype in ("f32", "u32"), line
        assert len(values) == int(count), (name, count)
        cases[name] = (dtype, float(tolerance), [int(v, 16) for v in values])
    assert len(cases) == 27, cases.keys()
    return cases


def compare_results(ptx_result, cubin_result):
    ptx, cubin = read_results(ptx_result), read_results(cubin_result)
    assert ptx.keys() == cubin.keys()
    total = changed = 0
    for name, (dtype, tolerance, before) in ptx.items():
        other_type, other_tolerance, after = cubin[name]
        assert dtype == other_type and tolerance == other_tolerance and len(before) == len(after)
        def value(bits):
            return struct.unpack("<f", struct.pack("<I", bits))[0] if dtype == "f32" else bits
        max_error = max(abs(value(a)-value(b)) for a, b in zip(before, after))
        different = sum(a != b for a, b in zip(before, after))
        print(f"PTX/CUBIN {name}: max_abs_delta={max_error:.9g}, bitwise_different={different}/{len(before)}")
        assert max_error <= 2*tolerance
        total += len(before)
        changed += different
    print(f"PTX/CUBIN total: bitwise_different={changed}/{total}")



def verify_native_host(args, work, artifact, env):
    """Build the actual std.cuda Vyx client, and run only for matching GPU SM."""
    native = work / "native-host"
    native.mkdir()
    shutil.copyfile(ROOT / "tests/cuda/hardware_host.vyx", native / "app.vyx")
    shutil.copyfile(artifact, native / "gpu.ptx")
    shutil.copyfile(artifact.with_suffix(".cubin"), native / "gpu.cubin")
    (native / "Vyx.toml").write_text("""[project]
name = "gpu_native_host"
default = "app"
[dependencies]
cuda = "std:cuda"
collections = "std:collections"
io = "std:io"
[targets.app]
sources = ["app.vyx"]
deps = ["cuda", "collections", "io"]
""", encoding="utf-8")
    receipt = native / "artifact.txt"
    run([args.compiler, "build", "-j2", "-O2", "--artifact-file", receipt], native, env)
    if args.hardware:
        run([Path(receipt.read_text().strip())], native, env, status=42)
        message = ("Native std.cuda: PTX and CUBIN, 6x185 values per image verified exactly; "
                   "sync/pinned async H2D-D2D-D2H, stream/event dependency, capture/replay, "
                   "cancel/no execution, checked ABI, explicit resource close")
        print(message)
        (native / "hardware.log").write_text(message + "\n", encoding="utf-8")



def verify(args, root):
    env = dict(os.environ, VYX_CLANG=str(args.clang), VYX_CMAKE=str(args.cmake), VYX_NINJA=str(args.ninja), VYX_STDLIB=str(ROOT / "stdlib"))
    fragment_model()
    suffix = ".exe" if os.name == "nt" else ""
    cpu = root / ("advanced" + suffix)
    for level in ("-O0", "-O2"):
        run([args.compiler, ROOT / "tests/shaped_advanced.vyx", level, "--emit=exe", "-o", cpu], root, env)
        run([cpu], root, env, status=42)
    source = (ROOT / "tests/gpu_foundation.vyx").read_text(encoding="utf-8")
    supported = run([args.clang, "--target=nvptx64-nvidia-cuda", "--print-supported-cpus"], root, env)
    archs = [("sm_80", "70")]
    if re.search(r"\bsm_120\b", supported):
        archs.append(("sm_120", "87"))
    ptxas = os.environ.get("VYX_TEST_PTXAS") or shutil.which("ptxas")
    cuobjdump = shutil.which("cuobjdump")
    assembler_help = run([ptxas, "--help"], root, env) if ptxas else ""
    device_sm = None
    matched_cubin = False
    for sm, ptx in archs:
        work = root / sm
        assembler = ptxas if ptxas and sm in assembler_help else None
        project(work, source, KERNELS, sm, ptx, assembler)
        receipt = work / "artifact.txt"
        manifest = work / "artifacts.json"
        run([args.compiler, "build", "-j2", "-O2", "--artifact-file", receipt, "--artifact-manifest", manifest,
             "--output-dir", "dist"], work, env)
        artifact = Path(receipt.read_text().strip())
        text = artifact.read_text(encoding="utf-8")
        for kernel in KERNELS:
            assert re.search(rf"\.entry\s+{kernel}\(", text), kernel
        for op in (f".target {sm}", "mma.sync.aligned.m16n8k8.row.col.f32.tf32.tf32.f32",
                   "mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32",
                   "mma.sync.aligned.m16n8k16.row.col.f32.bf16.bf16.f32",
                   "shfl.sync.bfly.b32", "bar.warp.sync", "bar.sync", "membar.cta", "membar.gl", "membar.sys",
                   "vote.sync.ballot.b32", "redux.sync.add.s32", ".shared", ".extern .shared", "trap;",
                   "cvt.rna.tf32.f32", "cvt.rn.f16.f32", "cvt.rn.bf16.f32", "ld.shared", "st.shared"):
            assert op in text, op
        ir_paths = list((work / ".vyx/build").rglob("gpu_foundation.bc.ll"))
        assert len(ir_paths) == 1, ir_paths
        ir = ir_paths[0].read_text(encoding="utf-8")
        attrs = dict(re.findall(r"^attributes #(\d+) = \{([^}]+)\}", ir, re.MULTILINE))
        calls = [line for line in ir.splitlines() if "call " in line and "@llvm.nvvm.mma." in line]
        assert len(calls) >= 4, calls
        for line in calls:
            group = re.search(r"#(\d+)(?:\s|$)", line)
            assert group and "convergent" in attrs[group[1]], line
        bundle = artifact.with_suffix(".ptx.h").read_text(encoding="utf-8")
        assert "vyx_gpu_launch_on_stream_tf32" in bundle and "vyx_gpu_launch_tf32" in bundle
        if assembler:
            cubin = artifact.with_suffix(".cubin")
            assert cubin.read_bytes()[:4] == b"\x7fELF"
            entries = json.loads(manifest.read_text(encoding="utf-8"))["artifacts"][0]["files"]
            checked = [f for f in entries if Path(f["path"]) == cubin and f["role"] == "companion"]
            assert len(checked) == 1 and checked[0]["sha256"] == hashlib.sha256(cubin.read_bytes()).hexdigest()
            if cuobjdump:
                sass = run([cuobjdump, "--dump-sass", cubin], work, env)
                for op in ("HMMA.1688.F32.TF32", "HMMA.16816.F32", "HMMA.16816.F32.BF16", "SHFL", "BAR", "LDS", "STS"):
                    assert op in sass, (sm, op)
            print(f"{sm}: {len(KERNELS)} kernels, PTX and offline CUBIN verified")
        else:
            print(f"{sm}: {len(KERNELS)} kernels, PTX verified (matching ptxas unavailable)")
        host = work / ("device_client" + suffix)
        libs = [] if os.name == "nt" else ["-ldl", "-lm"]
        run([args.clang, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-I", artifact.parent, ROOT / "tests/cuda/foundation.c", *libs, "-o", host], work, env)
        if not args.hardware and sm == archs[0][0] and assembler:
            verify_native_host(args, work, artifact, env)
        if args.hardware:
            # The baseline SM80 PTX is forward-JIT compatible on newer devices.
            # Matching native SM only: never try an incompatible CUBIN.
            if not device_sm or sm == f"sm_{device_sm}":
                ptx_result = work / "hardware-ptx.results"
                result = run([host, "--results", ptx_result], work, env)
                print(result, end="")
                (work / "hardware-ptx.log").write_text(result, encoding="utf-8")
                actual = re.search(r"\bsm=(\d+)\b", result)
                assert actual, result
                if device_sm:
                    assert device_sm == actual[1]
                device_sm = actual[1]
                read_results(ptx_result)
                if sm == f"sm_{device_sm}" and assembler:
                    cubin_result = work / "hardware-cubin.results"
                    result = run([host, cubin, "--results", cubin_result], work, env)
                    print(result, end="")
                    (work / "hardware-cubin.log").write_text(result, encoding="utf-8")
                    compare_results(ptx_result, cubin_result)
                    matched_cubin = True
                    verify_native_host(args, work, artifact, env)
    if args.hardware and not matched_cubin:
        print(f"Hardware PTX oracle passed; no matching offline CUBIN for SM {device_sm}")


    bad = root / "diagnostic"
    cases = (
        ("sm_75", "70", 'module diagnostic; export "C" {fn bad(o:*matrix<f32,16,8>,a:*matrix<f32,16,8>,b:*matrix<f32,8,8>)->void{matmul_tf32_into(o,a,b);}}', "sm_80"),
        ("sm_80", "70", 'module diagnostic; export "C" {fn bad(o:*matrix<f64,16,8>,a:*matrix<f64,16,8>,b:*matrix<f64,8,8>)->void{matmul_fp16_into(o,a,b);}}', "requires f32"),
        ("sm_80", "70", 'module diagnostic; export "C" {fn bad(o:*matrix<f32,16,8>,a:*matrix<f32,16,7>,b:*matrix<f32,8,8>)->void{matmul_bf16_into(o,a,b);}}', "inner dimensions"),
        ("sm_80", "70", 'module diagnostic; export "C" {fn bad(o:*vector<f64,4>,a:*vector<f64,4>)->void{softmax_warp_into(o,a);}}', "requires f32"),
        ("sm_80", "70", 'module diagnostic; export "C" {fn bad()->void{gpu_shared::<[u32;0]>();}}', "shared array"),
    )
    for sm, ptx, code, diagnostic in cases:
        project(bad, code, ["bad"], sm, ptx)
        message = run([args.compiler, "build", "-j2"], bad, env, status=1)
        assert diagnostic in message, message
    host_source = bad / "host.vyx"
    host_source.write_text("fn main()->i32{return gpu_thread_idx_x() as i32;}", encoding="utf-8")
    assert "requires an NVPTX" in run([args.compiler, host_source, "--emit=mir", "-o", bad / "bad.mir"], root, env, status=1)
    print("Target, dtype, shape and shared-size diagnostics verified. Hardware execution:", args.hardware)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("compiler", "clang", "cmake", "ninja"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--hardware", action="store_true")
    p.add_argument("--artifact-dir", type=Path, help="Retain artifacts and numeric results in a new directory")
    args = p.parse_args()
    if args.artifact_dir:
        root = args.artifact_dir.resolve()
        root.mkdir(parents=True, exist_ok=False)
        verify(args, root)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx gpu foundation ") as temporary:
            verify(args, Path(temporary))
