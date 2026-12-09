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
from project_packages import Package, Packages, version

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
    kernels: tuple = ()
    exports: tuple | None = None


PHASES = ("pre-build", "pre-configure", "post-configure", "pre-compile",
          "post-compile", "pre-link", "post-link", "post-build")


def dependency_specs(data, scope):
    entries = data.get(scope, {})
    if not isinstance(entries, dict):
        raise ValueError(f"{scope} must be a table")
    for alias, spec in entries.items():
        name(alias)
        table(spec, ("path", "git", "rev", "target", "version"), f"{scope}.{alias}")
        if ("git" in spec) == ("path" in spec) or ("rev" in spec) != ("git" in spec):
            raise ValueError(f"{scope}.{alias} requires path or git with rev")
        for key, value in spec.items():
            string(value, f"{scope}.{alias}.{key}")
        if "version" in spec:
            version(spec["version"])
    return entries


def load_project(path):
    with path.open("rb") as f:
        data = table(tomllib.load(f), ["project", "targets", "hooks", "platforms", "scripts",
                                      "dependencies", "build-dependencies"], "manifest")
    project = table(data.get("project"), ["name", "default", "schemas", "version", "description", "authors",
                                         "license", "repository", "homepage", "keywords"], "project")
    name(project.get("name"))
    for key in ("description", "license", "repository", "homepage"):
        if key in project:
            string(project[key], "project." + key)
    for key in ("authors", "keywords", "schemas"):
        if key in project:
            strings(project[key], "project." + key)
    if "version" in project:
        version(project["version"])
    targets = {}
    items = data.get("targets")
    if not isinstance(items, dict) or not items:
        raise ValueError("manifest requires [targets.NAME]")
    for key, value in items.items():
        name(key)
        table(value, ["kind", "sources", "deps", "libraries", "link_args", "kernels", "exports"], f"targets.{key}")
        kind = value.get("kind", "exe")
        if kind not in ("exe", "static", "shared", "object", "wasm", "nvptx"):
            raise ValueError(f"invalid target kind for {key}: {kind}")
        targets[key] = Target(kind, *(strings(value.get(k, []), f"{key}.{k}") for k in
                                       ("sources", "deps", "libraries", "link_args")))
        if not targets[key].sources:
            raise ValueError(f"target {key} has no sources")
        if "kernels" in value:
            if kind != "nvptx":
                raise ValueError("kernels requires kind=nvptx")
            targets[key].kernels = tuple(name(s) for s in strings(value["kernels"], f"{key}.kernels"))
        if "exports" in value:
            if kind != "wasm":
                raise ValueError("exports requires kind=wasm")
            targets[key].exports = tuple(name(s) for s in strings(value["exports"], f"{key}.exports"))
    dependencies = dependency_specs(data, "dependencies")
    build_deps = dependency_specs(data, "build-dependencies")
    duplicates = (targets.keys() & (dependencies.keys() | build_deps.keys())) | (dependencies.keys() & build_deps.keys())
    if duplicates:
        raise ValueError(f"ambiguous dependency or target name: {sorted(duplicates)[0]}")
    scripts = {}
    items = data.get("scripts", {})
    if not isinstance(items, dict):
        raise ValueError("scripts must be a table")
    for key, spec in items.items():
        name(key)
        table(spec, ("target", "sources", "deps", "libraries", "link_args", "args"), "scripts." + key)
        script = {"name": key, "args": strings(spec.get("args", []), key + ".args")}
        if "target" in spec:
            if spec.keys() - {"args", "target"}:
                raise ValueError(f"script {key} cannot override the referenced target's build settings")
            script["target"] = name(spec["target"])
        else:
            script["program"] = Target("exe", *(strings(spec.get(k, []), key + "." + k) for k in
                                                 ("sources", "deps", "libraries", "link_args")))
            if not script["program"].sources:
                raise ValueError(f"script {key} requires sources or target")
        scripts[key] = script
    hooks = table(data.get("hooks", {}), PHASES, "hooks")
    for k in hooks:
        hooks[k] = strings(hooks[k], f"hooks.{k}")
        for entry in hooks[k]:
            if entry not in scripts and Path(entry).suffix != ".vyx":
                raise ValueError(f"unknown build script in hooks.{k}: {entry}")
    platforms = data.get("platforms", {})
    if not isinstance(platforms, dict):
        raise ValueError("platforms must be a TOML table")
    for k, config in platforms.items():
        name(k)
        table(config, ["cpu", "sysroot", "runtime", "libraries", "link_args"], f"platforms.{k}")
    default = project.get("default")
    if default is not None and name(default) not in targets:
        raise ValueError(f"unknown default target: {default}")
    return Package(path, project, targets, dependencies, build_deps, scripts, hooks, platforms)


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
        f'[project]\nname = "{project}"\nversion = "0.1.0"\ndefault = "{project}"\n\n[targets."{project}"]\n'
        'kind = "exe"\nsources = ["src/main.vyx"]\n', encoding="utf-8")
    (dest / ".gitignore").write_text("/.vyx/\n", encoding="utf-8")
    print(dest / "Vyx.toml")


def command_output(args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def llvm_tool(clang, basename, variable):
    if variable in os.environ:
        return tool(os.environ[variable])
    versioned = clang.name.replace("clang", basename, 1)
    sibling = clang.with_name(versioned)
    return tool(sibling if sibling != clang and sibling.is_file() else basename)


def target_info(clang, triplet, cpu, sysroot):
    flags = ["--target=" + triplet]
    if cpu:
        flags.append(("-march=" if triplet.startswith(("x86_64", "i386", "i686", "nvptx")) else "-mcpu=") + cpu)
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
    if arch in ("wasm32", "wasm64"):
        system = "WebAssembly"
    elif arch in ("nvptx", "nvptx64"):
        system = "NVPTX"
    elif arch not in ("x86_64", "aarch64", "arm64") or layout[0] != "64":
        raise ValueError(f"unsupported project target ABI: {triple} (expected x86_64 or AArch64 LP64/LLP64)")
    elif "windows" in triple:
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

    device = system in ("WebAssembly", "NVPTX")
    if needs_linker and not device:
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
        elif system == "NVPTX":
            object_flags.append("-emit-llvm")
        elif system != "Windows" and not device:
            object_flags.append("-fPIC")
        schema_args = ["ATTRIBUTE_SCHEMAS", *schemas] if schemas else []
        emit("vyx_compile_modules", "modules", "PLAN", plan, "COMPILER", compiler, "CLANG", clang, "TARGET_FLAGS",
             *object_flags, "TARGET_ENV", *env, "TOOL_INPUTS", opt, translate, *schema_args, "SOURCES", *owners)

    for key in selected:
        label = "vyx_" + key
        target = targets[key]
        vyx = [p for p in inputs[key] if p.suffix == ".vyx"]
        other = [p for p in inputs[key] if p.suffix != ".vyx"]
        if device and target.kind != "object":
            closure = ordered_targets(targets, [key]) if target.kind != "static" else [key]
            libraries = [p for dep in reversed(closure) for p in targets[dep].libraries]
            libraries.extend(strings(platform.get("libraries", []), "platform libraries"))
            if runtime and target.kind != "static":
                libraries.append(runtime)
            libraries = [(root / p).resolve(strict=True) for p in libraries]
            link_flags = [arg for dep in closure for arg in targets[dep].link_args]
            link_flags.extend(strings(platform.get("link_args", []), "platform link_args"))
            if target.kind == "static":
                prefix = [llvm_tool(clang, "llvm-ar", "VYX_AR"), "rcs"]
                suffix = []
            elif target.kind == "wasm":
                prefix = [llvm_tool(clang, "wasm-ld", "VYX_WASM_LD"), "--no-entry"]
                if target.exports is None:
                    prefix.append("--export-all")
                else:
                    prefix.extend("--export=" + symbol for symbol in target.exports)
                if triple.startswith("wasm64"):
                    prefix.append("-mwasm64")
                prefix.extend([*link_flags, "-o"])
                suffix = libraries
            else:
                prefix = [sys.executable, Path(__file__).with_name("ptx.py"), clang,
                          llvm_tool(clang, "llvm-ar", "VYX_AR"),
                          json.dumps(flags), json.dumps(list(target.kernels)), json.dumps(link_flags)]
                suffix = libraries
            tools = list(dict.fromkeys([Path(prefix[0]), *(p for p in prefix if isinstance(p, Path))]))
            archives = ["vyx_" + dep for dep in reversed(closure) if dep != key]
            emit("vyx_device_target", label, key, target.kind, "COMMAND_PREFIX", *prefix,
                 "SOURCES", *vyx, "OBJECTS", *native_objects[key], "ARCHIVES", *archives,
                 "LIBRARIES", *suffix, "TOOLS", *tools)
            continue
        uses_cpp = any(p.suffix not in (".vyx", ".c") for dep in ordered_targets(targets, [key]) for p in inputs[dep])
        export_tool = []
        if target.kind == "shared" and vyx and system == "Windows" and "msvc" in triple:
            export_tool = ["COFF_NM", llvm_tool(clang, "llvm-nm", "VYX_NM")]
        emit("vyx_project_target", label, target.kind, key, *(["SOURCES", *vyx] if vyx else []),
             *(["NATIVE_OBJECTS", *native_objects[key]] if other else []), *export_tool,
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


def run_phase(phase, packages, owners, env, products, args, tools, active):
    for pkg in packages.order:
        if pkg.manifest in active or not pkg.hooks.get(phase):
            continue
        keys = [k for k, owner in owners.items() if owner is pkg]
        if not keys:
            continue
        metadata = pkg.metadata
        hook_env = dict(env, VYX_BUILD_PHASE=phase, VYX_PROJECT_ROOT=str(pkg.root),
                        VYX_PROJECT_NAME=pkg.name, VYX_PROJECT_VERSION=metadata.get("version", ""),
                        VYX_PROJECT_METADATA=json.dumps(metadata, ensure_ascii=False))
        parents = json.loads(hook_env["VYX_HOOK_PROJECTS"])
        hook_env["VYX_HOOK_PROJECTS"] = json.dumps([*parents, str(pkg.root)])
        hook_env.pop("VYX_ARTIFACT", None)
        paths = {k: str(products[k]) for k in keys if k in products}
        hook_env["VYX_ARTIFACTS"] = json.dumps(paths)
        if len(paths) == 1:
            hook_env["VYX_ARTIFACT"] = next(iter(paths.values()))
        for entry in pkg.hooks[phase]:
            script = pkg.scripts.get(entry)
            if script is None:
                path = (pkg.root / entry).resolve(strict=True)
                if path.suffix != ".vyx":
                    raise ValueError(f"unknown build script: {entry}")
                with tempfile.TemporaryDirectory(prefix="vyx-hook-") as temp:
                    exe = Path(temp) / ("hook.exe" if os.name == "nt" else "hook")
                    subprocess.run([tools[0], path, "--emit=exe", "-o", exe], cwd=pkg.root, env=hook_env, check=True)
                    subprocess.run([exe], cwd=pkg.root, env=hook_env, check=True)
                continue
            host = argparse.Namespace(**vars(args))
            host.command, host.triplet, host.target_cpu, host.sysroot = "build", None, None, None
            host.target, host.artifact_file = None, None
            host.build_dir = packages.root.root / ".vyx" / "scripts" / pkg.name / entry
            binary, = build_targets(host, tools, packages, pkg, script, (*active, pkg.manifest))
            subprocess.run([binary, *script["args"]], cwd=pkg.root, env=hook_env, check=True)


def build_targets(args, tools, packages, pkg, script=None, active=()):
    compiler, clang, host_runtime, opt, translate = tools
    manifest, root = pkg.manifest, pkg.root
    default = pkg.metadata.get("default")
    roots = args.target or ([default] if default else list(pkg.targets))
    targets, owners, roots = packages.graph(pkg, roots, script)
    selected = ordered_targets(targets, roots)
    if (args.command == "run" or script) and (len(roots) != 1 or targets[roots[0]].kind != "exe"):
        raise ValueError("run requires one executable target")
    if args.artifact_file and len(roots) != 1:
        raise ValueError("--artifact-file requires one target")
    if not 1 <= args.jobs <= 2147483647:
        raise ValueError("-j must be positive")
    compiler, clang, opt, translate = map(tool, (compiler, clang, opt, translate))
    driver_triple = command_output([clang, "-print-target-triple"])
    defaults = {"wasm": "wasm32-unknown-unknown", "nvptx": "nvptx64-nvidia-cuda"}
    families = {defaults.get(targets[k].kind, driver_triple) for k in roots}
    if len(families) > 1 and not args.triplet:
        products = []
        for family in sorted(families):
            batch = argparse.Namespace(**vars(args))
            batch.target = [k for k in roots if defaults.get(targets[k].kind, driver_triple) == family]
            products.extend(build_targets(batch, tools, packages, pkg))
        return products
    requested = name(args.triplet or next(iter(families)))
    platform = pkg.platforms.get(requested, {})
    sysroot = args.sysroot or platform.get("sysroot")
    if sysroot:
        sysroot = (root / string(sysroot, "sysroot")).resolve(strict=True)
    cpu = args.target_cpu or platform.get("cpu")
    if cpu:
        string(cpu, "cpu")
    triple, system, flags, layout = target_info(clang, requested, cpu, sysroot)
    for key in selected:
        kind = targets[key].kind
        required = {"wasm": "WebAssembly", "nvptx": "NVPTX"}.get(kind)
        if required and required != system:
            raise ValueError(f"kind={kind} requires a {required} target, got {triple}")
        if system in ("WebAssembly", "NVPTX") and kind in ("exe", "shared"):
            raise ValueError(f"kind={kind} is incompatible with {triple}")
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
    env.update(VYX_HOOK_PROJECTS=json.dumps(json.loads(env.get("VYX_HOOK_PROJECTS", "[]")) + [str(packages.root.root), str(root)]), VYX_PROJECT_ROOT=str(root), VYX_BUILD_DIR=str(build_dir),
               VYX_BUILD_TRIPLET=triple, VYX_BUILD_TARGETS=",".join(roots))
    # Hooks always run on the host, including when generating inputs for another ABI.
    for key in ("VYX_TARGET_LAYOUT", "VYX_TARGET_FLAGS"):
        env.pop(key, None)
    def phase(event, products=None):
        run_phase(event, packages, owners, env, products or {}, args, tools, active)

    phase("pre-build")
    phase("pre-configure")
    inputs = {k: sources(owners[k].root, targets[k]) for k in selected}
    plan = build_dir / "module-jobs.json"
    native_objects, native_jobs = scheduler.add_native_jobs(build_dir, inputs, targets, clang, flags, system)
    manifests = {p.manifest for p in owners.values()}
    schemas = list(dict.fromkeys((owner.root / schema).resolve(strict=True)
                                 for owner in packages.order if owner.manifest in manifests
                                 for schema in owner.metadata.get("schemas", [])))
    graph = make_graph(compiler, clang, opt, translate, system, triple, native_triple, flags, layout,
                       runtime, root, selected, targets, schemas,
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
    phase("post-configure")
    phase("pre-compile")
    has_modules = any(p.suffix == ".vyx" for paths in inputs.values() for p in paths)
    jobs = json.loads(plan.read_text(encoding="utf-8")) if has_modules else []
    scheduler.execute(compiler, host_runtime, jobs + native_jobs, args.jobs, build_dir)
    phase("post-compile")
    phase("pre-link")
    subprocess.run([cmake, "--build", build_dir, "--parallel", "1",
                    "--target", *["vyx_" + k for k in roots]], check=True)
    def product(key):
        receipt = build_dir / "products" / ("vyx_" + key + ".txt")
        return Path(receipt.read_text(encoding="utf-8")).resolve(strict=True)

    products = {key: product(key) for key in roots}
    for key in selected:
        if owners[key] is not pkg and owners[key].hooks and key not in products:
            receipt = build_dir / "products" / ("vyx_" + key + ".txt")
            if receipt.exists() and Path(receipt.read_text(encoding="utf-8")).is_file():
                products[key] = product(key)
    phase("post-link", products)
    phase("post-build", products)
    return [products[key] for key in roots]


def build(args, tools, run_args):
    manifest = Path(args.manifest).resolve(strict=True)
    if str(manifest.parent) in json.loads(os.environ.get("VYX_HOOK_PROJECTS", "[]")):
        raise ValueError("a build hook cannot recursively build its active project")
    with build_lock(manifest.parent / ".vyx"):
        packages = Packages(manifest, load_project)
        packages.lock(args.locked, atomic_write)
        if args.command == "metadata":
            print(json.dumps(packages.metadata(), ensure_ascii=False, indent=2))
            return 0
        products = build_targets(args, tools, packages, packages.root)
        if args.artifact_file:
            atomic_write(Path(args.artifact_file), (str(products[0]) + "\n").encode())
        for product in products:
            print(product, flush=True)
    if args.command == "run":
        return subprocess.run([products[0], *run_args], cwd=manifest.parent).returncode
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
        parser.add_argument("--locked", action="store_true")
        parser.add_argument("--build-dir", help="build output root (default: .vyx/build under the project)")
        parser.add_argument("--target", action="append", metavar="NAME")
        parser.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1)
        parser.add_argument("--triplet")
        parser.add_argument("--target-cpu")
        parser.add_argument("--sysroot")
        parser.add_argument("--artifact-file")
    metadata = commands.add_parser("metadata", help="show resolved packages, targets and build scripts as JSON")
    metadata.add_argument("--manifest", default="Vyx.toml")
    metadata.add_argument("--locked", action="store_true")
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
