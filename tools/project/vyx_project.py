"""TOML project frontend backed by the oneTBB compiler task graph."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

import scheduler
try:
    import tomllib
except ImportError:
    sys.exit("vyxc project commands require Python 3.11 or newer (set VYX_PYTHON)")

HELPER = Path(__file__).resolve().parents[2] / "cmake" / "VyxModules.cmake"
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")


def table(value, keys, where):
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be a TOML table")
    unknown = value.keys() - set(keys)
    if unknown:
        raise ValueError(f"unknown {where} key: {sorted(unknown)[0]}")
    return value


def string(value, where):
    if not isinstance(value, str) or not value:
        raise ValueError(f"{where} must be a nonempty string")
    return value


def strings(value, where):
    if not isinstance(value, list):
        raise ValueError(f"{where} must be a list of strings")
    return [string(item, where) for item in value]


def name(value):
    if not NAME.fullmatch(string(value, "name")):
        raise ValueError(f"invalid name: {value!r}")
    return value


def tool(executable):
    resolved = shutil.which(str(executable))
    if not resolved:
        raise ValueError(f"cannot find tool: {executable}")
    # Preserve the driver name (clang++ and clang may be the same symlink).
    return Path(resolved).absolute()


def atomic_write(path, data):
    if path.exists() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


@contextmanager
def build_lock(root):
    # A pre-build hook can generate sources shared by multiple target triples.
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            if lock.tell() == 0:
                lock.write(b"0")
                lock.flush()
            lock.seek(0)
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as error:
                    if error.errno != 13:
                        raise
                    time.sleep(0.1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@dataclass
class Target:
    kind: str
    sources: list
    deps: list
    libraries: list
    link_args: list


def load_project(path):
    with path.open("rb") as f:
        data = table(tomllib.load(f), ["project", "targets", "hooks", "platforms"], "manifest")
    project = table(data.get("project"), ["name", "default", "schemas"], "project")
    name(project.get("name"))
    targets = {}
    items = data.get("targets")
    if not isinstance(items, dict) or not items:
        raise ValueError("manifest requires [targets.NAME]")
    for key, value in items.items():
        name(key)
        table(value, ["kind", "sources", "deps", "libraries", "link_args"], f"targets.{key}")
        kind = value.get("kind", "exe")
        if kind not in ("exe", "static", "shared", "object"):
            raise ValueError(f"invalid target kind for {key}: {kind}")
        targets[key] = Target(kind, *(strings(value.get(k, []), f"{key}.{k}") for k in
                                       ("sources", "deps", "libraries", "link_args")))
        if not targets[key].sources:
            raise ValueError(f"target {key} has no sources")
    hooks = table(data.get("hooks", {}), ["pre-build", "post-build"], "hooks")
    for k in hooks:
        hooks[k] = strings(hooks[k], f"hooks.{k}")
    platforms = data.get("platforms", {})
    if not isinstance(platforms, dict):
        raise ValueError("platforms must be a TOML table")
    for k, config in platforms.items():
        name(k)
        table(config, ["cpu", "sysroot", "runtime", "libraries", "link_args"], f"platforms.{k}")
    default = project.get("default")
    if default is not None and name(default) not in targets:
        raise ValueError(f"unknown default target: {default}")
    return targets, default, strings(project.get("schemas", []), "project.schemas"), hooks, platforms


def ordered_targets(targets, roots):
    order, stack = [], []
    def visit(key):
        if key in stack:
            raise ValueError("target dependency cycle: " + " -> ".join(stack + [key]))
        if key in order:
            return
        if key not in targets:
            raise ValueError(f"unknown target: {key}")
        stack.append(key)
        for dep in targets[key].deps:
            visit(dep)
            if targets[dep].kind not in ("shared", "static"):
                raise ValueError(f"{key} depends on non-library target {dep}")
        stack.pop()
        order.append(key)
    for key in roots:
        visit(key)
    return order


def sources(root, target):
    found = []
    for pattern in target.sources:
        if Path(pattern).is_absolute():
            paths = [Path(pattern)]
        else:
            include_cache = ".vyx" in Path(pattern).parts
            paths = sorted(p for p in root.glob(pattern)
                           if p.is_file() and (include_cache or ".vyx" not in p.relative_to(root).parts))
        if not paths:
            raise ValueError(f"source pattern matches no files: {pattern}")
        for p in paths:
            p = p.resolve(strict=True)
            if not p.is_file() or p.suffix not in (".vyx", ".c", ".cc", ".cpp", ".cxx", ".C"):
                raise ValueError(f"unsupported source file: {p}")
            if p in found:
                raise ValueError(f"duplicate source: {p}")
            found.append(p)
    return found


def quote(arg):
    # CMake bracket arguments are literal, including quotes, backslashes and dollars.
    value = arg.as_posix() if isinstance(arg, Path) else str(arg)
    if ";" in value or "$<" in value or "\n" in value or "\0" in value:
        raise ValueError(f"value cannot be represented in the CMake build graph: {value!r}")
    eq = ""
    while (value + "]" + eq + "]").find("]" + eq + "]") != len(value):
        eq += "="
    return "[" + eq + "[" + value + "]" + eq + "]"


def cmake_call(command, *args):
    return command + "(" + " ".join(map(quote, args)) + ")"


def create(args):
    dest = Path(args.directory).resolve()
    project = name(args.name or dest.name)
    dest.mkdir(parents=True, exist_ok=True)
    if any(dest.iterdir()):
        raise ValueError(f"new project directory must be empty: {dest}")
    (dest / "src").mkdir()
    (dest / "src/main.vyx").write_text("module app;\n\nfn main() -> i32 { return 0; }\n", encoding="utf-8")
    (dest / "Vyx.toml").write_text(
        f'[project]\nname = "{project}"\ndefault = "{project}"\n\n[targets."{project}"]\n'
        'kind = "exe"\nsources = ["src/main.vyx"]\n', encoding="utf-8")
    (dest / ".gitignore").write_text("/.vyx/\n", encoding="utf-8")
    print(dest / "Vyx.toml")


def command_output(args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def target_info(clang, triplet, cpu, sysroot):
    flags = ["--target=" + triplet]
    if cpu:
        flags.append(("-march=" if triplet.startswith(("x86_64", "i386", "i686")) else "-mcpu=") + cpu)
    if sysroot:
        flags.append("--sysroot=" + str(sysroot))
    probe = ("const int vyx_layout[] = {sizeof(void*)*8, _Alignof(void*), "
             "_Alignof(__UINT8_TYPE__), _Alignof(__UINT16_TYPE__), _Alignof(__UINT32_TYPE__), "
             "_Alignof(__UINT64_TYPE__), _Alignof(float), _Alignof(double)};")
    # Use i32 elements so LLVM prints each result numerically.
    ir = command_output([clang, *flags, "-S", "-emit-llvm", "-x", "c", "-", "-o", "-"],
                        input=probe)
    triple = re.search(r'^target triple = "([^"]+)"', ir, re.M)[1]
    data = re.search(r'@vyx_layout = .*?\[8 x i32\] \[([^\]]+)\]', ir)
    if not data:
        raise ValueError(f"cannot determine Clang data layout for {triple}")
    layout = re.findall(r'i32 (\d+)', data[1])
    arch = triple.split("-")[0]
    if arch not in ("x86_64", "aarch64", "arm64") or layout[0] != "64":
        raise ValueError(f"unsupported project target ABI: {triple} (expected x86_64 or AArch64 LP64/LLP64)")
    if "windows" in triple:
        system = "Windows"
    elif "darwin" in triple or "macos" in triple:
        system = "Darwin"
    elif "android" in triple:
        system = "Android"
    elif "linux" in triple:
        system = "Linux"
    else:
        raise ValueError(f"unsupported project target system: {triple}")
    return triple, system, flags, ",".join(layout + [str(int(system == "Windows"))])


def make_graph(compiler, clang, opt, translate, system, triple, native_triple, flags, layout,
               runtime, root, selected, targets, schemas, platform, inputs, native_objects, plan):
    cpp = any(p.suffix in (".C", ".cpp", ".cc", ".cxx") for group in inputs.values() for p in group)
    needs_linker = any(targets[k].kind != "object" for k in selected)
    lines = ["cmake_minimum_required(VERSION 3.20)"]
    def emit(command, *args):
        lines.append(cmake_call(command, *args))

    if needs_linker:
        if triple != native_triple:
            emit("set", "CMAKE_SYSTEM_NAME", system)
            emit("set", "CMAKE_SYSTEM_PROCESSOR", triple.split("-")[0])
        emit("set", "CMAKE_TRY_COMPILE_TARGET_TYPE", "STATIC_LIBRARY")
        if system == "Windows" and "msvc" in triple:
            emit("set", "CMAKE_MSVC_RUNTIME_LIBRARY", "MultiThreaded")
        emit("set", "CMAKE_C_COMPILER", clang)
        emit("set", "CMAKE_C_COMPILER_TARGET", triple)
        if cpp:
            cxx = os.environ.get("VYX_CLANGXX") or re.sub(r"clang(?=(-[0-9]+)?(\.exe)?$)", "clang++", str(clang))
            emit("set", "CMAKE_CXX_COMPILER", tool(cxx))
            emit("set", "CMAKE_CXX_COMPILER_TARGET", triple)
        for flag in flags:
            if flag.startswith("--sysroot="):
                emit("set", "CMAKE_SYSROOT", flag.split("=", 1)[1])
        emit("project", "VyxProject", "LANGUAGES", *(["C", "CXX"] if cpp else ["C"]))
    else:
        emit("project", "VyxProject", "LANGUAGES", "NONE")
        emit("set", "CMAKE_C_OUTPUT_EXTENSION", ".obj" if system == "Windows" else ".o")
    emit("include", HELPER)
    owners = {}
    for key in selected:
        label = "vyx_" + key
        emit("set_property", "GLOBAL", "PROPERTY", "VYX_ALLOWED_" + label,
             *["vyx_" + k for k in ordered_targets(targets, [key])])
        for src in inputs[key]:
            if src.suffix == ".vyx":
                if src in owners:
                    raise ValueError(f"{src} belongs to both {owners[src]} and {key}")
                owners[src] = key
                emit("set_property", "SOURCE", src, "PROPERTY", "VYX_OWNER", label)

    if owners:
        env = ["VYX_TARGET_FLAGS=" + json.dumps(flags), "VYX_TARGET_LAYOUT=" + layout,
               "VYX_CLANG=" + str(clang), "VYX_MLIR_OPT=" + str(opt), "VYX_MLIR_TRANSLATE=" + str(translate)]
        object_flags = list(flags)
        if system == "Windows" and "msvc" in triple:
            # Match the Vyx driver's reproducible COFF output.
            object_flags.append("-mno-incremental-linker-compatible")
        elif system != "Windows":
            object_flags.append("-fPIC")
        schema_args = ["ATTRIBUTE_SCHEMAS", *schemas] if schemas else []
        emit("vyx_compile_modules", "modules", "PLAN", plan, "COMPILER", compiler, "CLANG", clang, "TARGET_FLAGS",
             *object_flags, "TARGET_ENV", *env, "TOOL_INPUTS", opt, translate, *schema_args, "SOURCES", *owners)

    for key in selected:
        label = "vyx_" + key
        target = targets[key]
        vyx = [p for p in inputs[key] if p.suffix == ".vyx"]
        other = [p for p in inputs[key] if p.suffix != ".vyx"]
        uses_cpp = any(p.suffix not in (".vyx", ".c") for dep in ordered_targets(targets, [key]) for p in inputs[dep])
        emit("vyx_project_target", label, target.kind, key, *(["SOURCES", *vyx] if vyx else []),
             *(["NATIVE_OBJECTS", *native_objects[key]] if other else []),
             "LINK_LANGUAGE", "CXX" if uses_cpp else "C")
        if target.kind == "object":
            for dep in target.deps:
                emit("add_dependencies", label, "vyx_" + dep)
            continue
        native_flags = [f for f in flags if f.startswith(("-mcpu=", "-march="))]
        if native_flags:
            emit("target_compile_options", label, "PRIVATE", *native_flags)
        emit("set_property", "TARGET", label, "PROPERTY", "POSITION_INDEPENDENT_CODE", "ON")
        scope = "PRIVATE" if target.kind == "exe" else "PUBLIC"
        libs = ["vyx_" + dep for dep in target.deps]
        for library in target.libraries + strings(platform.get("libraries", []), "platform libraries"):
            libs.append((root / library).resolve(strict=True))
        if target.kind != "static":
            if system == "Windows" and "msvc" in triple:
                # LLVM IR objects lack the CRT default-library directive emitted for C.
                libs.append("libcmt")
            if runtime:
                libs.append(runtime)
            if system in ("Linux", "Android"):
                libs.append("m")
        if libs:
            emit("target_link_libraries", label, scope, *libs)
        link_args = target.link_args + strings(platform.get("link_args", []), "platform link_args")
        if system == "Windows" and "msvc" in triple and target.kind in ("exe", "shared"):
            link_args = ["LINKER:/Brepro", *link_args]
        if link_args:
            emit("target_link_options", label, "INTERFACE" if target.kind == "static" else "PRIVATE", *link_args)
    return "\n".join(lines) + "\n"


def run_hooks(files, root, compiler, env):
    for source in files:
        path = (root / source).resolve(strict=True)
        if path.suffix != ".vyx":
            raise ValueError(f"expected a Vyx hook source: {path}")
        with tempfile.TemporaryDirectory(prefix="vyx-hook-") as temp:
            program = Path(temp) / ("hook.exe" if os.name == "nt" else "hook")
            subprocess.run([compiler, path, "--emit=exe", "-o", program], cwd=root, env=env, check=True)
            subprocess.run([program], cwd=root, env=env, check=True)


def build(args, tools, run_args):
    compiler, clang, host_runtime, opt, translate = tools
    manifest = Path(args.manifest).resolve(strict=True)
    root = manifest.parent
    targets, default, schemas, hooks, platforms = load_project(manifest)
    roots = args.target or ([default] if default else list(targets))
    selected = ordered_targets(targets, roots)
    if args.command == "run" and (len(roots) != 1 or targets[roots[0]].kind != "exe"):
        raise ValueError("run requires one executable target")
    if args.artifact_file and len(roots) != 1:
        raise ValueError("--artifact-file requires one target")
    if not 1 <= args.jobs <= 2147483647:
        raise ValueError("-j must be positive")
    compiler, clang, opt, translate = map(tool, (compiler, clang, opt, translate))
    driver_triple = command_output([clang, "-print-target-triple"])
    requested = name(args.triplet or driver_triple)
    platform = platforms.get(requested, {})
    sysroot = args.sysroot or platform.get("sysroot")
    if sysroot:
        sysroot = (root / string(sysroot, "sysroot")).resolve(strict=True)
    cpu = args.target_cpu or platform.get("cpu")
    if cpu:
        string(cpu, "cpu")
    triple, system, flags, layout = target_info(clang, requested, cpu, sysroot)
    # LLVM IR may include an inferred deployment or MSVC version omitted by
    # the driver. Compare canonical triples produced by the same Clang probe.
    native_triple = triple if requested == driver_triple else target_info(clang, driver_triple, None, None)[0]
    cross = triple != native_triple
    if args.command == "run" and cross:
        raise ValueError(f"run requires the host ABI {native_triple}; selected {triple}")
    runtime = platform.get("runtime")
    if runtime:
        runtime = (root / string(runtime, "runtime")).resolve(strict=True)
    elif not cross:
        runtime = Path(host_runtime).resolve(strict=True)
    cmake = tool(os.environ.get("VYX_CMAKE", "cmake"))
    ninja = tool(os.environ.get("VYX_NINJA", "ninja"))
    # CMake caches the compiler after language detection; isolate different toolchains.
    build_type = os.environ.get("CMAKE_BUILD_TYPE")
    identity = json.dumps([str(manifest), str(clang), os.getenv("VYX_CLANGXX"), str(ninja), flags, build_type])
    variant = hashlib.sha256(identity.encode()).hexdigest()[:12]
    storage = root / ".vyx"
    build_root = Path(args.build_dir).resolve() if args.build_dir else storage / "build"
    base = build_root / triple / variant
    generated, build_dir = base / "config", base / "work"
    env = os.environ.copy()
    if str(manifest) in json.loads(env.get("VYX_HOOK_PROJECTS", "[]")):
        raise ValueError("a build hook cannot recursively build its active project")
    env.update(VYX_HOOK_PROJECTS=json.dumps(json.loads(env.get("VYX_HOOK_PROJECTS", "[]")) + [str(manifest)]), VYX_PROJECT_ROOT=str(root), VYX_BUILD_DIR=str(build_dir),
               VYX_BUILD_TRIPLET=triple, VYX_BUILD_TARGETS=",".join(roots))
    # Hooks always run on the host, including when generating inputs for another ABI.
    for key in ("VYX_TARGET_LAYOUT", "VYX_TARGET_FLAGS"):
        env.pop(key, None)
    with build_lock(storage):
        run_hooks(hooks.get("pre-build", []), root, compiler, env)
        inputs = {k: sources(root, targets[k]) for k in selected}
        plan = build_dir / "module-jobs.json"
        native_objects, native_jobs = scheduler.add_native_jobs(build_dir, inputs, targets, clang, flags, system)
        graph = make_graph(compiler, clang, opt, translate, system, triple, native_triple, flags, layout,
                           runtime, root, selected, targets, [(root / s).resolve(strict=True) for s in schemas],
                           platform, inputs, native_objects, plan)
        atomic_write(generated / "CMakeLists.txt", graph.encode())
        if not (build_dir / "build.ninja").exists():
            configure = [cmake, "-S", generated, "-B", build_dir, "-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={ninja}"]
            if build_type:
                configure.append(f"-DCMAKE_BUILD_TYPE={build_type}")
            subprocess.run(configure, check=True)
        else:
            # Refresh the scanner graph if manifest, schema, or module imports changed.
            subprocess.run([ninja, "-C", build_dir, "-j1", "build.ninja"], check=True)
        has_modules = any(p.suffix == ".vyx" for paths in inputs.values() for p in paths)
        jobs = json.loads(plan.read_text(encoding="utf-8")) if has_modules else []
        scheduler.execute(compiler, host_runtime, jobs + native_jobs, args.jobs, build_dir)
        subprocess.run([cmake, "--build", build_dir, "--parallel", "1",
                        "--target", *["vyx_" + k for k in roots]], check=True)
        products = [Path((build_dir / "products" / ("vyx_" + k + ".txt")).read_text()).resolve(strict=True)
                    for k in roots]
        if len(products) == 1:
            env["VYX_ARTIFACT"] = str(products[0])
        run_hooks(hooks.get("post-build", []), root, compiler, env)
        if args.artifact_file:
            atomic_write(Path(args.artifact_file), (str(products[0]) + "\n").encode())
        for product in products:
            print(product, flush=True)
    if args.command == "run":
        return subprocess.run([products[0], *run_args], cwd=root).returncode
    return 0


def main(argv):
    compiler, clang, runtime, opt, translate, cmake, *argv = argv
    os.environ.setdefault("VYX_CMAKE", cmake)
    cli = argparse.ArgumentParser(prog="vyxc")
    commands = cli.add_subparsers(dest="command", required=True)
    new = commands.add_parser("new", help="create a Vyx project")
    new.add_argument("directory")
    new.add_argument("--name")
    for command in ("build", "run"):
        parser = commands.add_parser(command)
        parser.add_argument("--manifest", default="Vyx.toml")
        parser.add_argument("--build-dir", help="build output root (default: .vyx/build under the project)")
        parser.add_argument("--target", action="append", metavar="NAME")
        parser.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1)
        parser.add_argument("--triplet")
        parser.add_argument("--target-cpu")
        parser.add_argument("--sysroot")
        parser.add_argument("--artifact-file")
    run_args = []
    if argv[:1] == ["run"] and "--" in argv:
        split = argv.index("--")
        argv, run_args = argv[:split], argv[split+1:]
    args = cli.parse_args(argv)
    if args.command == "new":
        create(args)
        return 0
    return build(args, (compiler, clang, runtime, opt, translate), run_args)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"vyxc project: {error}")
