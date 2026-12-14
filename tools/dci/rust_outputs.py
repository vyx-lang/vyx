"""Observe rustc's completed MaybeUninit::write operations before LLVM inlining."""
from pathlib import Path
import re
import shutil

from dci_adapter_rust import RustAdapterError


def support(suffix):
    path = Path(__file__).with_name("runtime") / "rust_outputs.rs"
    return path.read_text(encoding="utf8").replace("SUFFIX", suffix)


# The only shared state is a pointer to the active stack frame on this thread.
# Its first word is the callback from the matching Rust expression. Keeping the
# exchange in the observed object makes an uninstrumented archive fail to link.
TRACKER = """
@__dci_active_SUFFIX = internal thread_local global ptr null, align 8

define ptr @__dci_swap_SUFFIX(ptr %next) nounwind {
  %old = load ptr, ptr @__dci_active_SUFFIX, align 8
  store ptr %next, ptr @__dci_active_SUFFIX, align 8
  ret ptr %old
}

define internal void @__dci_written_SUFFIX(ptr %address) nounwind {
  %current = load ptr, ptr @__dci_active_SUFFIX, align 8
  %live = icmp ne ptr %current, null
  br i1 %live, label %active, label %done
active:
  %notify = load ptr, ptr %current, align 8
  call void %notify(ptr %current, ptr %address)
  br label %done
done:
  ret void
}
"""


def observe(ir, suffix):
    # Match the standard library definition, never a user method called write.
    # The returned &mut T points at a fully initialized T, including when
    # rustc lowered the store to a memcpy for an indirect payload.
    pattern = re.compile(
        r"^; core::mem::maybe_uninit::MaybeUninit<[^>\n]+>::write\n"
        r"(?:;[^\n]*\n)*define [^\n]+\{\n.*?^\}", re.M | re.S)
    count = 0

    def instrument(match):
        nonlocal count
        def notify(ret):
            return f"  call void @__dci_written_{suffix}(ptr {ret[1]})\n{ret[0]}"
        body, n = re.subn(r"^  ret ptr (%[-\w.]+)$", notify, match[0], flags=re.M)
        if n == 0:
            raise RustAdapterError("unknown MaybeUninit::write return ABI")
        count += 1
        return body

    result = pattern.sub(instrument, ir)
    if not count:
        raise RustAdapterError("out requires observable MaybeUninit::write in the producer crate, "
                               "compile with -Copt-level=0 -Cno-prepopulate-passes -Ccodegen-units=1")
    return result + TRACKER.replace("SUFFIX", suffix)


def instrument_archive(run, temp, ir_path, archive, native, suffix, triple):
    if archive.resolve() == native.resolve():
        raise RustAdapterError("output archive would overwrite the original Rust library")
    ir = ir_path.read_text(encoding="utf8")
    identity = re.search(r"^; ModuleID = '([\w.-]+)'$", ir, re.M)
    if not identity or f'target triple = "{triple}"' not in ir:
        raise RustAdapterError("incompatible Rust output instrumentation target or module identity")
    ar = shutil.which("llvm-ar") or "llvm-ar"
    members = run(ar, "t", str(archive)).stdout.splitlines()
    objects = [m for m in members if m.endswith(identity[1] + ".rcgu.o")]
    if len(objects) != 1 or Path(objects[0]).name != objects[0]:
        raise RustAdapterError("provider archive has no unique codegen unit matching its LLVM IR")
    path = temp / "observed.ll"
    path.write_text(observe(ir, suffix), encoding="utf8")
    run("clang", "--target=" + triple, "-x", "ir", "-O1", "-fPIC" if "linux" in triple else "-fms-runtime-lib=dll",
        "-c", str(path), "-o", objects[0])
    # Replace exactly the application object. Rust's allocator, compiler
    # builtins, std, panic runtime and any linked dependencies stay intact.
    result = temp / "observed.a"
    shutil.copyfile(archive, result)
    run(ar, "r", str(result), objects[0])
    shutil.copyfile(result, native)
