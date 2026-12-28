"""End-to-end tests through the installed-style vyxc project commands."""
import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile


def executed_log(log):
    """Exclude explicit Cache rows without hiding actual work diagnostics."""
    return "\n".join(line for line in log.splitlines() if not re.match(r"^\[\d+/\d+\] Cache\b", line))

def verify(compiler, root):
    def run(*args, code=0):
        result = subprocess.run([compiler,*args[:1],*(["--verbose"] if args[0] in ("build","check","run","test") else []),*args[1:]], cwd=root, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode != code:
            raise AssertionError(f"{args}: expected {code}, got {result.returncode}\n{result.stdout}")
        return result.stdout

    run("new", "demo")
    root = root / "demo"
    run("run", "-j2")
    assert "empty" in run("new", ".", code=1)
    config = """[project]
name = "demo"
default = "client"

[targets.client]
sources = ["src/main.vyx"]
deps = ["utils"]
[targets.utils]
kind = "static"
sources = ["parts/*.vyx", "extra.c", "answer.cpp"]
[targets.plugin]
kind = "shared"
sources = ["plugin.vyx", "export.c"]
[targets.one]
kind = "object"
sources = ["foreign.vyx"]
[hooks]
pre-build = ["pre.vyx"]
post-build = ["post.vyx"]
"""
    manifest = root / "Vyx.toml"
    manifest.write_text(config)
    (root / "parts").mkdir()
    for filename, text in {
        "src/main.vyx": ("module app; use util; struct Status { code: i32 } "
                         "static var status: Status = Status { code: 0 }; "
                         "fn main(argc:i32, argv:rawptr)->i32 {status.code = answer(); return status.code+argc;}"),
        "parts/a.vyx": 'module util; extern "C" { fn extra()->i32; } pub fn answer()->i32 {return part()+extra();}',
        "parts/b.vyx": "module util; fn part()->i32 {return 38;}",
        "extra.c": "int extra_cpp(void); int extra(void) { return extra_cpp(); }",
        "answer.cpp": '#include <string>\nextern "C" int extra_cpp() { return int(std::string("ok").size()); }',
        "plugin.vyx": ('module plugin; pub fn id(a:i32)->i32 {return a;} '
                       '@[repr(C)] struct Answer { left:i32, right:i32 } '
                       'extern "C" { fn native_answer(value:Answer)->Answer; } '
                       'export "C" { fn vyx_plugin_answer(value:i32)->i32 {return id(value)+2;} '
                       'fn vyx_plugin_next()->i32 {static var n = 40; n += 1; return n;} '
                       'fn vyx_plugin_record(value:Answer)->Answer {return native_answer(value);} }'),
        "export.c": ("#ifdef _WIN32\n__declspec(dllexport)\n#endif\nint exported(void) { return 1; }\n"
                     "typedef struct { int left, right; } Answer;\n"
                     "Answer native_answer(Answer value) { value.right += 2; return value; }\n"),
        "foreign.vyx": "module foreign; pub fn width()->usize {return sizeof::<usize>();}",
        "pre.vyx": 'extern "C" {fn putchar(c:i32)->i32;} fn main()->i32 {putchar(80);putchar(10);return 0;}',
        "post.vyx": 'extern "C" {fn putchar(c:i32)->i32;} fn main()->i32 {putchar(81);putchar(10);return 0;}',
    }.items():
        (root / filename).write_text(text)
    # A batch has the same per-file imports and attributes as independent scans.
    scan = root / "scan.vyx"
    scan.write_text('module bindings; @[dcib_import("api.dcib")] extern "dci" { pub fn answer()->i32; }')
    paths = [scan, root / "src/main.vyx", root / "parts/a.vyx"]
    expected = [run(path, "--emit=deps") for path in paths]
    assert "dci api.dcib" in expected[0] and "dci " not in expected[1]
    assert json.loads(run(*paths, "--emit=deps")) == expected
    assert "overwrite" in run(*paths, "--emit=deps", "-o", paths[-1], code=1)
    log = run("build", "-j4", "--artifact-file", "product.txt")
    assert "P" in log.splitlines() and "Q" in log.splitlines(), log
    exe = Path((root / "product.txt").read_text().strip())
    assert exe.is_file()
    assert subprocess.run([exe, "argument"]).returncode == 42
    run("run", "--", "argument", code=42)
    run("run", "-O2", "--", "argument", code=42)
    # All five are application arguments, even if they look like build syntax.
    run("run", "--", "", "a;b", "COMMAND", "TIMEOUT", "--", code=46)
    timestamp = exe.stat().st_mtime_ns
    assert "jobs executed 0" in run("build", "-j2")
    assert exe.stat().st_mtime_ns == timestamp
    edited = root / "parts/b.vyx"
    edited.write_text(edited.read_text().replace("38", "39"))
    log = run("build")
    assert "Compiling Vyx module util" in executed_log(log) and "Compiling Vyx module app" not in executed_log(log), log
    assert subprocess.run([exe, "argument"]).returncode == 43
    log = run("build")
    executed = executed_log(log)
    assert "Publishing" not in executed and "Compiling" not in executed and "Configuring" not in executed, log
    assert re.search(r"(?m)^\[\d+/\d+\] Cache\b", log), log
    edited.write_text(edited.read_text() + "\npub fn extra_value()->i32 {return 0;}")
    log = run("build")
    assert "Compiling Vyx module app" in executed_log(log), log
    assert subprocess.run([exe, "argument"]).returncode == 43
    manifest.write_text(config.replace('kind = "static"', 'kind = "shared"'))
    run("run", "--", "argument", code=43)
    manifest.write_text(config)
    run("build", "--target", "plugin", "--artifact-file", "plugin.txt")
    import ctypes
    library = ctypes.CDLL((root / "plugin.txt").read_text().strip())
    assert (library.vyx_plugin_next(), library.vyx_plugin_next()) == (41, 42)
    assert library.exported() == 1
    library.vyx_plugin_answer.argtypes = [ctypes.c_int32]
    library.vyx_plugin_answer.restype = ctypes.c_int32
    assert library.vyx_plugin_answer(40) == 42

    class Answer(ctypes.Structure):
        _fields_ = [("left", ctypes.c_int32), ("right", ctypes.c_int32)]

    library.vyx_plugin_record.argtypes = [Answer]
    library.vyx_plugin_record.restype = Answer
    pair = library.vyx_plugin_record(Answer(20, 20))
    assert (pair.left, pair.right) == (20, 22)
    # Free the Windows loader reference before the temporary project is removed.
    if os.name == "nt":
        assert not hasattr(library, "__vyx_static_enter")
        import _ctypes
        _ctypes.FreeLibrary(library._handle)
    (root / "foreign.vyx").write_text("module foreign; pub fn width()->usize {var n = sizeof::<usize>(); return n;}")
    run("build", "--target", "one", "--triplet", "aarch64-unknown-linux-gnu", "--mir-opt=0",
        "--llvm-opt=2", "--artifact-file", "obj.txt")
    object_path = Path((root / "obj.txt").read_text().strip())
    obj = object_path.read_bytes()
    assert obj[:5] == b"\x7fELF\x02" and int.from_bytes(obj[18:20], "little") == 183
    optimized_ir = (object_path.parents[1] / "vyx" / "modules" / "objects" / "foreign.o.ll").read_text(encoding="utf-8")
    assert 'target triple = "aarch64-unknown-linux-gnu"' in optimized_ir and "alloca" not in optimized_ir
    # These freestanding objects require no foreign SDK. Check both the file
    # format and the machine field so a silent host fallback cannot pass.
    for triple, offset, expected in (
        ("x86_64-unknown-linux-gnu", 18, b"\x3e\x00"),
        ("aarch64-linux-android24", 18, b"\xb7\x00"),
        ("x86_64-apple-darwin", 4, b"\x07\x00\x00\x01"),
        ("arm64-apple-darwin", 4, b"\x0c\x00\x00\x01"),
        ("x86_64-pc-windows-msvc", 0, b"\x64\x86"),
    ):
        run("build", "--target", "one", "--triplet", triple, "--artifact-file", "obj.txt")
        header = Path((root / "obj.txt").read_text().strip()).read_bytes()[:32]
        assert header[offset:offset + len(expected)] == expected, (triple, header)
        if "apple" in triple:
            assert header[:4] == b"\xcf\xfa\xed\xfe", (triple, header)
        elif "linux" in triple:
            assert header[:5] == b"\x7fELF\x02", (triple, header)
    manifest.write_text(config.replace('deps = ["utils"]', 'deps = ["absent"]'))
    assert "unknown target: absent" in run("build", code=1)
    manifest.write_text(config.replace('kind = "static"', 'kind = "static"\ndeps = ["client"]'))
    assert "cycle" in run("build", code=1)
    manifest.write_text(config.replace('deps = ["utils"]', 'deps = []'))
    assert "undeclared target dependency" in run("build", "--target", "client", "--target", "utils", code=1)
    manifest.write_text(config)
    # Consume a library whose producer did not use this project's build tree.
    import shutil
    cc = os.environ.get("VYX_CLANG", "clang")
    archive = root / "foreign lib.a"
    ar = shutil.which("llvm-ar", path=str(Path(shutil.which(cc)).parent)) or shutil.which("ar")
    (root / "foreign.c").write_text("int extra(void) { return 2; }")
    subprocess.run([cc, "-c", "foreign.c", "-o", "foreign.o"], cwd=root, check=True)
    subprocess.run([ar, "rcs", archive, "foreign.o"], cwd=root, check=True)
    binary_config = config.replace('"parts/*.vyx", "extra.c", "answer.cpp"',
                                   '"parts/*.vyx", "answer.cpp"').replace(
        '[targets.plugin]', 'deps = ["foreignlib"]\n[targets.foreignlib]\n'
        'kind = "prebuilt"\nartifact = "foreign lib.a"\n[targets.plugin]')
    manifest.write_text(binary_config)
    run("run", "--", "argument", code=43)
    run("build", "--target", "foreignlib", "--artifact-file", "archive.txt")
    assert Path((root / "archive.txt").read_text().strip()) == archive
    archive.unlink()
    assert "missing prebuilt artifact" in run("build", code=1)
    # Only the archive and its interface are present when compiling the consumer.
    provider = root / "sdk.vyx"
    provider.write_text("module sdk.math; fn private_add(x:i32)->i32{return x+1;} "
                        "pub fn increment(x:i32)->i32{return private_add(x);}")
    run(provider, "--emit=vyi", "-o", "installed.vyi")
    run(provider, "--emit=obj", "-o", "sdk.o")
    subprocess.run([ar, "rcs", archive, "sdk.o"], cwd=root, check=True)
    provider.unlink()
    (root / "sdk-client.vyx").write_text("module app; use sdk.math; fn main()->i32{return increment(41);}")
    manifest.write_text('[project]\nname="client"\ndefault="app"\n[targets.app]\n'
                        'sources=["sdk-client.vyx"]\ndeps=["binary"]\n[targets.binary]\n'
                        'kind="prebuilt"\nartifact="foreign lib.a"\ninterfaces=["installed.vyi"]\n')
    run("run", code=42)
    manifest.write_text(config)
    (root / "pre.vyx").write_text("fn main()->i32 {return 5;}")
    assert "Q" not in run("build", code=1).splitlines()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("compiler", "cmake", "ninja"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    os.environ.update(VYX_CMAKE=args.cmake, VYX_NINJA=args.ninja, VYX_PYTHON=str(Path(tempfile.gettempdir()) / "vyx-unavailable-python"))
    with tempfile.TemporaryDirectory(prefix="vyx project with spaces ") as folder:
        verify(args.compiler, Path(folder))
