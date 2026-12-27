"""Real freestanding Apple project dSYM generation/export, without target execution."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


TRIPLE = "arm64-apple-macos12"
ROOT = Path(__file__).resolve().parents[1]


def verify(args, root):
    env = dict(os.environ, VYX_CLANG=str(args.clang), VYX_CMAKE=str(args.cmake),
               VYX_NINJA=str(args.ninja), VYX_DSYMUTIL=str(args.dsymutil),
               VYX_STDLIB=str(ROOT / "stdlib"))

    def run(command, ok=True, config=env):
        p = subprocess.run(list(map(str, command)), cwd=root, env=config, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
        assert (p.returncode == 0) == ok, (command, p.returncode, p.stdout)
        return p.stdout

    # Freestanding LLVM/lld fixture only: the lazy binder stub makes dyld's
    # symbol reference linkable without a libSystem SDK. Neither product is
    # executed or claimed to be an SDK-complete macOS application.
    (root / "runtime.c").write_text('void unused_runtime(void) {}\n'
        '__asm__(".globl dyld_stub_binder\\n dyld_stub_binder:\\n ret");\n', encoding="utf-8")
    run([args.clang, "--target=" + TRIPLE, "-c", "runtime.c", "-o", "runtime.o"])
    run([args.ar, "rcs", "runtime.a", "runtime.o"])
    (root / "Vyx.toml").write_text(f'''[project]
name = "debug_bundle"
default = "app"
[targets.app]
sources = ["app.vyx"]
deps = ["provider"]
link_args = ["-u", "dyld_stub_binder"]
[targets.provider]
kind = "shared"
sources = ["provider.vyx"]
[platforms."{TRIPLE}"]
runtime = "runtime.a"
toolchain_args = ["-fuse-ld=lld", "-nostdlib"]
''', encoding="utf-8")
    (root / "app.vyx").write_text("module app;\nuse provider;\nfn main()->i32 {\n"
        "    var value=answer();\n    value+=1;\n    return value;\n}\n", encoding="utf-8")
    (root / "provider.vyx").write_text("module provider;\npub fn answer()->i32 {\n"
        "    var value=40;\n    value+=1;\n    return value;\n}\n", encoding="utf-8")

    def build(*options, debug=True, ok=True, config=env):
        return run([args.compiler, "build", "-j2", *(('-g',) if debug else ()),
                    "--triplet", TRIPLE, *options], ok=ok, config=config)

    options = ("--target", "app", "--artifact-manifest", "manifest.json", "--output-dir", "export")
    dest = root / "export" / TRIPLE / "app"

    def receipt():
        doc = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        assert doc["schema"] == 1 and doc["project"] == "debug_bundle"
        record, = doc["artifacts"]
        assert record["kind"] == "exe" and record["requested_triplet"] == TRIPLE
        assert Path(record["primary"]) == dest / "app"
        entries = record["files"]
        assert {Path(f["path"]).name for f in entries if f["role"] in ("primary", "shared-dependency")} == {"app", "libprovider.dylib"}
        for f in entries:
            path = Path(f["path"])
            data = path.read_bytes()
            assert hashlib.sha256(data).hexdigest() == f["sha256"] and len(data) == f["size"], f
            assert Path(f["build_path"]).read_bytes() == data, f
            if f["role"] == "debug-symbol":
                assert path == dest / f["relative_path"] and not path.is_symlink(), f
            else:
                assert "relative_path" not in f and path.parent == dest, f
        for name, source in (("app", "app.vyx"), ("libprovider.dylib", "provider.vyx")):
            bundle = dest / (name + ".dSYM")
            required = {f"{name}.dSYM/Contents/Info.plist", f"{name}.dSYM/Contents/Resources/DWARF/{name}"}
            recorded = {f["relative_path"] for f in entries if f["role"] == "debug-symbol" and f["relative_path"].startswith(name + ".dSYM/")}
            assert required <= recorded, recorded
            assert recorded == {p.relative_to(dest).as_posix() for p in bundle.rglob("*") if p.is_file()}, recorded
            uuids = run([args.dwarfdump, "--uuid", dest / name, bundle])
            ids = re.findall(r"UUID: ([0-9A-Fa-f-]+)", uuids)
            assert len(ids) == 2 and ids[0] == ids[1], uuids
            lines = run([args.dwarfdump, "--debug-line", bundle])
            assert source in lines and re.search(r"0x[0-9a-f]+\s+[345]\s", lines), lines
            print(name, "matching UUID", ids[0], "source line table and", len(recorded), "hashed bundle files", flush=True)
        return entries

    first = build(*options)
    assert "Generating out/app.dSYM" in first and "Generating out/libprovider.dylib.dSYM" in first, first
    entries = receipt()
    warm = build(*options)
    assert "no work to do" in warm and "Generating out/" not in warm, warm
    receipt()

    # Missing generated debug outputs must regenerate their symbol edge,
    # including optional dsymutil relocation YAML not known at configure time.
    required = next(f for f in entries if f.get("relative_path") == "app.dSYM/Contents/Resources/DWARF/app")
    Path(required["build_path"]).unlink()
    repaired = build(*options)
    assert "Generating out/app.dSYM" in repaired and "Linking C executable" not in repaired, repaired
    entries = receipt()
    relocation = next((f for f in entries if f.get("relative_path", "").endswith("/app.yml")), None)
    if relocation:
        Path(relocation["build_path"]).unlink()
        repaired = build(*options)
        assert "Generating out/app.dSYM" in repaired and "Linking C executable" not in repaired, repaired
        receipt()

    # A nested receipt may not overwrite a debug member; a destination link
    # cannot redirect a copy; unrelated files in a pre-existing bundle are
    # explicitly rejected and not silently removed or exported.
    plist = dest / "app.dSYM/Contents/Info.plist"
    previous = plist.read_bytes()
    failed = build("--target", "app", "--artifact-manifest", str(plist), "--output-dir", "export", ok=False)
    assert "receipt would overwrite" in failed and plist.read_bytes() == previous, failed
    extra = dest / "app.dSYM/Contents/extra-user-file"
    extra.write_bytes(b"untouched")
    failed = build(*options, ok=False)
    assert "unexpected member" in failed and extra.read_bytes() == b"untouched", failed
    extra.unlink()
    if os.name == "posix":
        outside = root / "outside.txt"; outside.write_bytes(b"unchanged")
        plist.unlink(); plist.symlink_to(outside)
        failed = build(*options, ok=False)
        assert "destination is a link" in failed and outside.read_bytes() == b"unchanged" and plist.is_symlink(), failed
        plist.unlink(); build(*options); receipt()

    build("--target", "provider", "--artifact-manifest", "shared.json", "--output-dir", "export")
    shared, = json.loads((root / "shared.json").read_text())["artifacts"]
    assert shared["kind"] == "shared" and any(f["role"] == "debug-symbol" for f in shared["files"])
    build("--target", "app", "--artifact-manifest", "release.json", "--output-dir", "release", debug=False)
    release, = json.loads((root / "release.json").read_text())["artifacts"]
    assert all(f["role"] != "debug-symbol" for f in release["files"])
    assert not list((root / "release").rglob("*.dSYM"))
    print("Mach-O project exe/shared dSYM, safe nested export, cache repair and release isolation PASS")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("compiler", "clang", "cmake", "ninja", "ar", "dsymutil", "dwarfdump"):
        p.add_argument("--" + name, required=True, type=Path)
    p.add_argument("--work", type=Path)
    args = p.parse_args()
    if args.work:
        root = args.work.resolve(); root.mkdir(parents=True, exist_ok=False)
        verify(args, root)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx-project-dsym-") as temp:
            verify(args, Path(temp))
