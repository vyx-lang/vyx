"""Observe completed Rust output writes before inlining across producer crates."""
from pathlib import Path
import re
import shutil

from dci_adapter_rust import RustAdapterError, llvm_argument_parts

RUNTIME = Path(__file__).with_name("runtime")


def support(suffix):
    return (RUNTIME / "rust_outputs.rs").read_text(encoding="utf8").replace("SUFFIX", suffix)


def helpers(paths):
    """Pair independently built rlibs with rustc's sibling pre-inlining IR."""
    result = {}
    for path in paths:
        library = Path(path).resolve(strict=True)
        match = re.fullmatch(r"lib([A-Za-z_]\w*)(?:-[\w.-]+)?\.rlib", library.name)
        if not match or match[1] in result:
            raise RustAdapterError(f"invalid or duplicate Rust helper library: {library}")
        ir = library.with_name(library.stem[3:] + ".ll")
        if not ir.is_file():
            raise RustAdapterError(f"missing helper LLVM IR {ir}, compile with --emit=llvm-ir,link")
        result[match[1]] = (library, ir)
    return result


def observe(ir, suffix):
    # Only observe successful returns from the standard library definitions.
    # In particular, as_mut_ptr alone and unwinding paths do not initialize T.
    pattern = re.compile(
        r"^; core::(?:mem::maybe_uninit::MaybeUninit<[^\n]+>|ptr::mut_ptr::<impl \*mut [^\n]+>)::write\n"
        r"(?:;[^\n]*\n)*define [^@\n]+@(?:\"[^\"\n]+\"|[^\s(]+)\((?P<args>[^\n]*)\) [^\n]*\{\n.*?^\}",
        re.M | re.S)
    hook = f"__dci_written_{suffix}"

    def instrument(match):
        raw = match[0].startswith("; core::ptr::")
        # *mut T::write returns (), so use its destination argument. With
        # MaybeUninit::write the returned &mut T is the initialized address.
        if raw:
            args = llvm_argument_parts(match["args"])
            dest = re.fullmatch(r"ptr\b.*? (%[-\w.]+)", args[0]) if args else None
            if not dest:
                raise RustAdapterError("unknown *mut T::write destination ABI")
        ret = r"void" if raw else r"ptr (%[-\w.]+)"

        def notify(line):
            address = dest[1] if raw else line[1]
            return f"  call void @{hook}(ptr {address})\n{line[0]}"

        body, n = re.subn(r"^  ret " + ret + r"(?:, !dbg !\d+)?$", notify, match[0], flags=re.M)
        if not n:
            raise RustAdapterError("unknown Rust output write return ABI")
        return body

    result, count = pattern.subn(instrument, ir)
    if count:
        result += f"\ndeclare void @{hook}(ptr) nounwind\n"
    return result, count


def instrument_archive(run, temp, rustc, inputs, archive, native, suffix, triple, discovered=()):
    ar = shutil.which("llvm-ar") or "llvm-ar"
    members = run(ar, "t", str(archive)).stdout.splitlines()
    replacements = []
    writers = []
    units = [(name, path, None) for name, path in inputs.items()]
    units.extend((dep.crate_name, dep.ir, dep) for dep in discovered)
    for name, ir_path, dep in units:
        # Cargo can compile a declared dependency which rustc never links.
        if dep and not any(m.startswith(dep.ir.stem + ".") for m in members):
            continue
        ir = ir_path.read_text(encoding="utf8")
        identity = re.search(r"^; ModuleID = '([\w.-]+)'$", ir, re.M)
        if (not identity or not identity[1].startswith(name + ".")
                or f'target triple = "{triple}"' not in ir):
            raise RustAdapterError(f"incompatible Rust output target or module identity for {name}")
        objects = [m for m in members if m.endswith("." + identity[1] + ".rcgu.o")]
        if len(objects) != 1 or Path(objects[0]).name != objects[0]:
            raise RustAdapterError(f"provider archive has no unique codegen unit for {name} matching its LLVM IR")
        observed, count = observe(ir, suffix)
        if not count:
            continue
        path = temp / "observed.ll"
        path.write_text(observed, encoding="utf8")
        run("clang", "--target=" + triple, "-x", "ir", "-O1", "-fPIC" if "linux" in triple else "-fms-runtime-lib=dll",
            "-c", str(path), "-o", objects[0])
        replacements.append(objects[0])
        if dep:
            writers.append(dict(package_id=dep.package_id, crate_name=name, write_definitions=count))
    if not replacements:
        raise RustAdapterError("out requires observable MaybeUninit::write or *mut T::write in the provider "
                               "or a --helper-rlib, compile with -Copt-level=0 -Cno-prepopulate-passes -Ccodegen-units=1")

    # A single Rust object in the paired archive owns the synchronization
    # state. It is shared even by consumers in distinct translation units.
    registry = (RUNTIME / "rust_output_registry.rs").read_text(encoding="utf8")
    (temp / "registry.rs").write_text(registry.replace("SUFFIX", suffix), encoding="utf8")
    obj = f"dci_registry_{suffix}.o"
    run(rustc, "registry.rs", "--crate-name", f"dci_registry_{suffix}", "--crate-type=lib",
        "--edition=2021", "--target", triple, "-Cpanic=unwind", "-Copt-level=2", "-Ccodegen-units=1",
        "--emit=obj", "-o", obj)
    result = temp / "observed.a"
    shutil.copyfile(archive, result)
    run(ar, "r", str(result), *replacements, obj)
    shutil.copyfile(result, native)
    return sorted(writers, key=lambda writer: writer["package_id"])
