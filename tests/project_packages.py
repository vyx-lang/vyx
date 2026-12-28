"""Exercise package resolution, host build dependencies and script lifecycle through vyxc."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def verify(compiler, root):
    def run(*args, status=0, streams=False):
        proc = subprocess.run([compiler, *args], cwd=root, text=True, capture_output=True)
        if proc.returncode != status:
            raise AssertionError(f"{args}: {proc.returncode}\n{proc.stdout}\n{proc.stderr}")
        return proc if streams else (proc.stdout if not status else proc.stderr)

    def write(name, data):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")

    def git(*args):
        return subprocess.check_output(["git", "-C", root / "common", *args], text=True).strip()

    write("common/Vyx.toml", '[project]\nname="common"\nversion="1.2.3"\n[targets.math]\nkind="static"\nsources=["common.vyx"]')
    write("common/common.vyx", "module common; pub fn answer()->i32 { return 40; }")
    git("init", "--quiet")
    git("add", ".")
    git("-c", "user.email=test@example.invalid", "-c", "user.name=Test", "-c", "commit.gpgsign=false",
        "commit", "-qm", "fixture")
    revision = git("rev-parse", "HEAD")
    write("local/Vyx.toml", f'''[project]
name="util"
version="2.0.0"
[dependencies.core]
git="../common"
rev="{revision}"
version="1.2.3"
[targets.util]
kind="static"
sources=["util.vyx"]
deps=["core"]
''')
    write("local/util.vyx", "module util; use common; pub fn answer2()->i32 {return answer()+2;}")
    write("host/Vyx.toml", '''[project]
name="host"
[targets.lib]
kind="static"
sources=["support.vyx"]
[targets.tool]
sources=["tool.vyx"]
''')
    write("host/support.vyx", "module support; pub fn phase_value()->i32 {return 42;}")
    write("host/tool.vyx", 'module tool; extern "C" {fn putchar(c:i32)->i32;} fn main(argc:i32,argv:rawptr)->i32 {putchar(88);putchar(10);return argc-2;}')
    write("scripts/run.vyx", 'module generator; use support; extern "C" {fn record(code:i32)->i32;} fn main()->i32 {return record(phase_value());}')
    write("scripts/record.c", '''#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int record(int value) {
    const char *phase = getenv("VYX_BUILD_PHASE");
    if (!phase || value != 42 || strcmp(getenv("VYX_PROJECT_VERSION"), "1.0.0")) return 7;
    FILE *log = fopen("phases.txt", "a");
    if (!log) return 8;
    fprintf(log, "%s\\n", phase);
    fclose(log);
    if (!strcmp(phase, "pre-configure")) {
        FILE *f = fopen("generated.vyx", "w");
        if (!f) return 9;
        fputs("module app; use util; fn main()->i32 {return answer2();}", f);
        fclose(f);
    }
    if (!strcmp(phase, "post-link") && !getenv("VYX_ARTIFACT")) return 10;
    return 0;
}
''')
    phases = ["pre-build", "pre-configure", "post-configure", "pre-compile", "post-compile", "pre-link", "post-link", "post-build"]
    config = '''[project]
name = "demo"
version = "1.0.0"
description = "package smoke test"
license = "MIT"
authors = ["compiler team"]
keywords = ["test"]
default = "app"
[dependencies]
helpers = {path="local", version="2.0.0"}
[build-dependencies]
hostlib = {path="host", target="lib"}
hosttool = {path="host", target="tool"}
[targets.app]
sources = ["generated.vyx"]
deps = ["helpers"]
[targets.cross]
kind = "object"
sources = ["cross.vyx"]
[scripts.record]
sources = ["scripts/run.vyx", "scripts/record.c"]
deps = ["hostlib"]
[scripts.extra]
target = "hosttool"
args = ["exec"]
[hooks]
''' + "\n".join(f'{phase} = ["record", "extra"]' if phase == "pre-build" else f'{phase} = ["record"]' for phase in phases)
    write("Vyx.toml", config)
    write("cross.vyx", "module foreign; pub fn value()->usize {return sizeof::<usize>();}")
    assert "Vyx.lock" in run("metadata", "--locked", status=1)
    metadata = json.loads(run("metadata"))
    packages = {p["name"]: p for p in metadata["packages"]}
    assert set(packages) == {"demo", "host", "util", "common"}
    assert packages["demo"]["authors"] == ["compiler team"]
    assert packages["demo"]["scripts"]["record"]["program"]["deps"] == ["hostlib"]
    assert not (root / "phases.txt").exists()
    lock = (root / "Vyx.lock").read_bytes()
    assert revision.encode() in lock
    # Both builds below must work from the pinned checkout without its origin.
    (root / "common").rename(root / "offline")
    result = run("build", "--locked", "-j2", "--artifact-file", "app.txt", streams=True)
    # Build hook diagnostics intentionally go to stderr: only the requested
    # executable may write program stdout during vyxc run. Check the exact
    # output and channel, rather than silently allowing the hook to disappear.
    assert "X" in result.stderr.splitlines() and "X" not in result.stdout.splitlines(), (result.stdout, result.stderr)
    assert (root / "phases.txt").read_text().splitlines() == phases
    assert subprocess.run([Path((root / "app.txt").read_text().strip())]).returncode == 42
    run("build", "--locked", "--target", "cross", "--triplet", "aarch64-unknown-linux-gnu", "--artifact-file", "cross.txt")
    obj = Path((root / "cross.txt").read_text().strip()).read_bytes()
    assert obj[:4] == b"\x7fELF" and int.from_bytes(obj[18:20], "little") == 183
    assert (root / "phases.txt").read_text().splitlines() == phases * 2
    assert (root / "Vyx.lock").read_bytes() == lock
    # A failed middle phase must prevent downstream hooks and the artifact receipt.
    write("stop.vyx", "fn main()->i32 {return 9;}")
    write("Vyx.toml", config.replace('post-compile = ["record"]', 'post-compile = ["record", "stop.vyx"]'))
    run("build", "--artifact-file", "failed.txt", status=1)
    assert (root / "phases.txt").read_text().splitlines() == phases * 2 + phases[:5]
    assert not (root / "failed.txt").exists()
    write("Vyx.toml", config.replace('deps = ["helpers"]', 'deps = ["hostlib"]'))
    assert "build dependency" in run("build", status=1)
    write("Vyx.toml", config.replace('version="2.0.0"', 'version="3.0.0"'))
    assert "requires 3.0.0" in run("build", status=1)
    write("Vyx.toml", config)
    (root / "Vyx.lock").write_text("format = 999\n")
    assert "out of date" in run("metadata", "--locked", status=1)
    write("local/Vyx.toml", '[project]\nname="util"\nversion="2.0.0"\n[dependencies]\nback={path=".."}\n[targets.util]\nsources=["util.vyx"]')
    assert "cycle" in run("metadata", status=1)


def verify_qualified_targets(compiler, root):
    """Package names, target names and root targets may all contain dots."""
    root.mkdir()
    for package, target, module, value in (("image", "codec.rgb", "palette", 7),
                                          ("image.codec", "rgb", "codec", 30)):
        directory = root / package
        directory.mkdir()
        (directory / "Vyx.toml").write_text(
            f'[project]\nname="{package}"\n[targets."{target}"]\nkind="static"\nsources=["lib.vyx"]\n')
        (directory / "lib.vyx").write_text(f'module {module}; pub fn {module}_value()->i32 {{return {value};}}')
    (root / "local.vyx").write_text('module localpart; pub fn local_value()->i32 {return 5;}')
    (root / "main.vyx").write_text(
        'module app; use palette; use codec; use localpart; '
        'fn main()->i32 {return palette_value()+codec_value()+local_value();}')
    manifest = '''[project]
name="viewer"
default="viewer"
[dependencies]
colors={path="image", target="codec.rgb"}
engine={path="image.codec", target="rgb"}
[targets."pkg.image.codec.rgb"]
kind="static"
sources=["local.vyx"]
[targets.viewer]
sources=["main.vyx"]
deps=DEPENDENCIES
'''
    for deps in (("colors", "engine", "pkg.image.codec.rgb"), ("pkg.image.codec.rgb", "engine", "colors")):
        (root / "Vyx.toml").write_text(manifest.replace("DEPENDENCIES", json.dumps(deps)))
        result = subprocess.run([compiler, "run", "-j2"], cwd=root, text=True, capture_output=True)
        if result.returncode != 42:
            raise AssertionError(f'{deps}: expected 42, got {result.returncode}\n{result.stdout}\n{result.stderr}')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("compiler", "cmake", "ninja"):
        parser.add_argument("--" + option, required=True)
    args = parser.parse_args()
    os.environ.update(VYX_CMAKE=args.cmake, VYX_NINJA=args.ninja, VYX_PYTHON=str(Path(tempfile.gettempdir()) / "vyx-unavailable-python"))
    with tempfile.TemporaryDirectory(prefix="vyx packages ") as temp:
        verify(args.compiler, Path(temp))
        verify_qualified_targets(args.compiler, Path(temp) / "qualified targets")
