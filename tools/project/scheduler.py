"""Execute compiler and native translation-unit jobs on the host oneTBB arena."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def library_path(compiler, host_runtime):
    if os.environ.get("VYX_PARALLEL"):
        return Path(os.environ["VYX_PARALLEL"]).resolve(strict=True)
    filename = ("vyx_parallel.dll" if os.name == "nt" else
                "libvyx_parallel.dylib" if sys.platform == "darwin" else "libvyx_parallel.so")
    for folder in (compiler.parent, compiler.parent.parent / "lib", Path(host_runtime).resolve().parent):
        if (folder / filename).is_file():
            return folder / filename
    raise ValueError(f"missing host scheduler {filename} alongside {compiler}; set VYX_PARALLEL")


def read_dependencies(path):
    # Clang emits make syntax with escaped spaces, hash signs and continuations.
    # -MT fixes the target name so drive letters in prerequisites stay intact.
    text = path.read_text(encoding="utf-8").replace("\\\n", " ").removeprefix("vyx_object:")
    words = re.findall(r"(?:\\[\s#\\]|[^\s])+", text)
    return [re.sub(r"\\([\s#\\])", r"\1", w).replace("$$", "$") for w in words]


def add_native_jobs(build_dir, inputs, targets, clang, flags, system):
    jobs = []
    outputs = {key: [] for key in inputs}
    for key, files in inputs.items():
        for src in files:
            if src.suffix == ".vyx":
                continue
            identity = hashlib.sha256(str(src).encode()).hexdigest()[:20]
            obj = build_dir / "native" / key / (identity + (".obj" if system == "Windows" else ".o"))
            depfile = obj.with_suffix(".d")
            language = "c" if src.suffix == ".c" else "c++"
            driver = clang
            if language == "c++" and os.getenv("VYX_CLANGXX"):
                driver = shutil.which(os.environ["VYX_CLANGXX"])
                if not driver:
                    raise ValueError(f"cannot find C++ driver: {os.environ['VYX_CLANGXX']}")
            args = [str(driver), *flags, "-x", language]
            if system == "NVPTX":
                args.append("-emit-llvm")
            elif system not in ("Windows", "WebAssembly"):
                args.append("-fPIC")
            if targets[key].kind == "shared":
                args.append("-Dvyx_" + re.sub(r"\W", "_", key) + "_EXPORTS")
            args += ["-MD", "-MF", str(depfile), "-MT", "vyx_object", "-c", str(src), "-o", str(obj) + ".tmp"]
            jobs.append(dict(output=str(obj), inputs=[str(src), str(driver)], depfile=str(depfile),
                             commands=[args], publish_temp=True, label=f"Compiling {language} {src.name}"))
            outputs[key].append(obj)
    return outputs, jobs


def file_version(path):
    stat = path.stat()
    return (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def execute(compiler, host_runtime, jobs, workers, build_dir):
    """Inputs referencing another job's output are DAG edges, including interface dependencies."""
    if not jobs:
        return
    lib = ctypes.CDLL(str(library_path(compiler, host_runtime)))
    callback_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
    integer_ptr = ctypes.POINTER(ctypes.c_int)
    run = lib.vyx_parallel_run
    run.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, integer_ptr, integer_ptr,
                    callback_type, ctypes.c_void_p]
    run.restype = ctypes.c_int
    producers = {Path(job["output"]): i for i, job in enumerate(jobs)}
    if len(producers) != len(jobs):
        raise ValueError("two build jobs produce the same output")
    edges = sorted({(producers[Path(path)], i) for i, job in enumerate(jobs)
                    for path in job["inputs"] if Path(path) in producers})
    parents = (ctypes.c_int * len(edges))(*(p for p, _ in edges))
    children = (ctypes.c_int * len(edges))(*(c for _, c in edges))
    errors = []
    state_dir = build_dir / "task-state"
    state_dir.mkdir(parents=True, exist_ok=True)
    environment = {key: os.getenv(key) for key in ("INCLUDE", "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH",
                   "SDKROOT", "MACOSX_DEPLOYMENT_TARGET", "VYX_DCI_DIRECT", "VYX_PYTHON", "PATH")}

    def signature(job):
        inputs = [Path(path) for path in job["inputs"]]
        if "depfile" in job:
            inputs.extend(Path(p) for p in read_dependencies(Path(job["depfile"])))
        files = [(str(p), file_version(p if p.is_absolute() else build_dir / p)) for p in inputs]
        return hashlib.sha256(json.dumps([job, environment, files, file_version(Path(job["output"]))],
                                         sort_keys=True).encode()).hexdigest()

    @callback_type
    def perform(index, context):
        try:
            job = jobs[index]
            out = Path(job["output"])
            stamp = state_dir / hashlib.sha256(str(out).encode()).hexdigest()
            try:
                if stamp.read_text() == signature(job):
                    return 0
            except FileNotFoundError:
                pass
            # Invalidate before executing so partial failures always retry.
            stamp.unlink(missing_ok=True)
            out.parent.mkdir(parents=True, exist_ok=True)
            print(job["label"], flush=True)
            for argv in job["commands"]:
                subprocess.run(argv, check=True, cwd=build_dir)
            if job.get("publish_temp"):
                os.replace(str(out) + ".tmp", out)
            stamp.write_text(signature(job))
            return 0
        except BaseException as error:
            # Exceptions cannot cross the C ABI. Propagate after all active work finishes.
            errors.append(error)
            return 1

    status = run(workers, len(jobs), len(edges), parents, children, perform, None)
    if errors:
        raise errors[0]
    if status:
        raise ValueError(f"oneTBB rejected the project task graph (status {status})")
