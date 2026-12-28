"""Host-native project linker: direct tools, diamond archives, incremental artifacts."""
from __future__ import annotations

import argparse
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def verify(compiler: Path, root: Path) -> None:
    env = dict(os.environ, VYX_CMAKE=str(root / "forbidden-cmake"),
               VYX_NINJA=str(root / "forbidden-ninja"))
    manifest = root / "Vyx.toml"
    manifest.write_text("""
[project]
name = "native-link"
default = "app"

[targets.base]
kind = "static"
sources = ["base.vyx"]

[targets.left]
kind = "static"
sources = ["left.vyx"]
deps = ["base"]

[targets.right]
kind = "static"
sources = ["right.vyx"]
deps = ["base"]

[targets.app]
kind = "exe"
sources = ["main.vyx"]
deps = ["left", "right"]

[targets.plugin]
kind = "shared"
sources = ["plugin.vyx"]

[targets.single]
kind = "object"
sources = ["single.vyx"]

[targets.tests]
kind = "exe"
test = true
sources = ["tests.vyx"]
""".lstrip(), encoding="utf-8")
    sources = {
        "base.vyx": "module basis; pub fn base()->i32 {return 17;}",
        "left.vyx": "module branch.left; use basis; pub fn left()->i32 {return base()+1;}",
        "right.vyx": "module branch.right; use basis; pub fn right()->i32 {return base()+6;}",
        "main.vyx": "module app; use branch.left; use branch.right; fn main()->i32{return left()+right()+1;}",
        "plugin.vyx": 'module plug; export "C" {fn native_answer(v:i32)->i32{return v+2;}}',
        "single.vyx": "module one; pub fn width()->usize{return sizeof::<usize>();}",
        "tests.vyx": "module tests; fn main()->i32{return 0;}",
    }
    for filename, source in sources.items():
        (root / filename).write_text(source + "\n", encoding="utf-8")

    def run(*args: object, code: int = 0) -> str:
        p = subprocess.run([str(compiler),str(args[0]),*(["--verbose"] if args[0] in ("build","check","run","test") else []),*map(str,args[1:])], cwd=root,
                           env=env, capture_output=True, text=True, timeout=180)
        log = p.stdout + p.stderr
        assert p.returncode == code, (args, p.returncode, log)
        assert "CMake Error" not in log and "forbidden-cmake" not in log, log
        assert "forbidden-ninja" not in log, log
        return log

    def build(target: str, *args: object) -> tuple[Path, str]:
        receipt = root / "artifact.txt"
        log = run("build", "--target", target, "-j2", "--artifact-file", receipt, *args)
        p = Path(receipt.read_text(encoding="utf-8").strip())
        assert p.is_file(), (target, p, log)
        return p, log

    run("check", "--target", "app", "-j2")
    executable, first = build("app")
    assert subprocess.run([executable], cwd=root).returncode == 42
    previous = executable.stat().st_mtime_ns
    again, warm = build("app")
    assert executable == again and again.stat().st_mtime_ns == previous, warm
    assert "Linking app" not in warm and "Archiving base" not in warm, warm

    # Preserve source mtime deliberately. Content, not just timestamps,
    # must invalidate the producer and the dependent final link.
    source = root / "base.vyx"
    old_stat = source.stat()
    source.write_text(sources["base.vyx"].replace("17", "18") + "\n", encoding="utf-8")
    os.utime(source, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
    changed, log = build("app")
    assert subprocess.run([changed], cwd=root).returncode == 44, log
    assert "Archiving base" in log and "Linking app" in log, log
    changed.unlink()
    restored, log = build("app")
    assert restored.is_file() and subprocess.run([restored], cwd=root).returncode == 44, log

    base, _ = build("base")
    assert base.read_bytes().startswith(b"!<arch>\n")
    before = base.stat()
    base.write_bytes(b"corrupted archive")
    os.utime(base, ns=(before.st_atime_ns, before.st_mtime_ns))
    replacement, log = build("base")
    assert replacement.read_bytes().startswith(b"!<arch>\n"), log

    single, _ = build("single")
    assert len(single.read_bytes()) > 32
    plugin, _ = build("plugin")
    library = ctypes.CDLL(str(plugin))
    library.native_answer.argtypes = [ctypes.c_int32]
    library.native_answer.restype = ctypes.c_int32
    assert library.native_answer(40) == 42
    if os.name == "nt":
        import _ctypes
        _ctypes.FreeLibrary(library._handle)
    # A prebuilt shared dependency lives outside the native output directory.
    # Windows requires its import library at link time and its DLL at run
    # time. ELF exercises SONAME aliases backed by a versioned real file.
    vendor = root / "vendor"
    vendor.mkdir()
    if os.name == "nt":
        artifact = vendor / plugin.name
        shutil.copy2(plugin, artifact)
        imp = plugin.with_suffix(".lib")
        if not imp.exists():
            imp = plugin.with_suffix(".dll.a")
        shutil.copy2(imp, vendor / imp.name)
    elif plugin.suffix == ".so":
        real = vendor / (plugin.name + ".7.2")
        shutil.copy2(plugin, real)
        (vendor / (plugin.name + ".7")).symlink_to(real.name)
        artifact = vendor / plugin.name
        artifact.symlink_to(real.name)
    else:
        artifact = vendor / plugin.name
        shutil.copy2(plugin, artifact)
    # The artifact is deliberately selected through an external directory,
    # not linked by reaching into another native target's build cache.
    with manifest.open("a", encoding="utf-8") as output:
        output.write(f'\n[targets.vendor]\nkind = "prebuilt"\nartifact = "vendor/{artifact.name}"\n'
                     '\n[targets.consumer]\nkind = "exe"\nsources = ["consumer.vyx"]\ndeps = ["vendor"]\n')
    (root / "consumer.vyx").write_text(
        'module consumer; extern "C" {fn native_answer(v:i32)->i32;} '
        'fn main()->i32{return native_answer(40);}\n', encoding="utf-8")
    consumer, log = build("consumer")
    deployed = consumer.parent / artifact.name
    assert deployed.is_file() and not deployed.is_symlink(), log
    # Running must still succeed after removing the prebuilt source directory:
    # the output-side loader alias/DLL is self-sufficient for this fixture.
    moved = root / "vendor-away"
    vendor.rename(moved)
    try:
        assert subprocess.run([consumer], cwd=root).returncode == 42, log
    finally:
        moved.rename(vendor)
    deployed.unlink()
    rebuilt, log = build("consumer")
    assert rebuilt == consumer and deployed.is_file() and not deployed.is_symlink(), log
    assert subprocess.run([rebuilt], cwd=root).returncode == 42, log
    debug, _ = build("app", "--debug")
    if os.name == "nt":
        assert Path(str(debug) + ".pdb").read_bytes().startswith(b"Microsoft C/C++ MSF")
    run("test", "-j2")
    run("run", "--target", "app", "-j2", code=44)
    print("Native host target linker: diamond, artifact corruption/deletion, debug, ctypes, prebuilt runtime deployment and run/test passed")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler", type=Path, required=True)
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx native linker ") as d:
        verify(a.compiler.resolve(strict=True), Path(d))
