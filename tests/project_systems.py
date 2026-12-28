"""Link native libraries and select manifest sections using the target ABI."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def verify(args, root):
    env = dict(os.environ, VYX_CLANG=args.clang, VYX_CMAKE=args.cmake, VYX_NINJA=args.ninja)
    host = subprocess.check_output([args.clang, "-print-target-triple"], text=True, env=env).strip()
    system = "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else sys.platform
    other = "linux" if system == "windows" else "windows"
    manifest = root / "Vyx.toml"
    receipt = root / "artifact.txt"

    def run(*flags, status=0):
        command = [args.compiler,*flags[:1],*(["--verbose"] if flags[0] in ("build","check","run","test") else []),*flags[1:]]
        result = subprocess.run(command, cwd=root, env=env, text=True, capture_output=True)
        assert result.returncode == status, (command, result.returncode, result.stdout, result.stderr)
        return result.stdout if flags[0] == "metadata" and status == 0 else result.stdout + result.stderr

    def archive(path, symbol, result, target=host):
        path.parent.mkdir(parents=True, exist_ok=True)
        source = root / "native.c"
        source.write_text(f"int {symbol}(void) {{ return {result}; }}\n")
        subprocess.run([args.clang, "--target=" + target, "-c", source, "-o", root / "native.o"],
                       check=True, env=env)
        subprocess.run([args.ar, "rcs", path, root / "native.o"], check=True, env=env)

    named_dir = root / "named libraries"
    named_file = "vyx_named.lib" if "windows-msvc" in host else "libvyx_named.a"
    archive(root / "common lib.a", "common_answer", 1)
    archive(named_dir / named_file, "named_answer", 2)
    exact = root / "exact.a"
    archive(exact, "exact_answer", 3)
    archive(root / "legacy lib.a", "legacy_answer", 4)
    archive(root / "provider" / "native" / "provider lib.a", "provider_answer", 5)
    archive(root / "files" / "selected.a", "prebuilt_answer", 7)

    (root / "provider" / "Vyx.toml").write_text(f"""[project]
name = "provider"
[targets.provider]
kind = "static"
sources = ["provider.vyx"]
[systems.{system}]
libs = ["native/provider lib.a"]
""")
    (root / "provider" / "provider.vyx").write_text("""
module provider;
extern "C" { fn provider_answer() -> i32; }
pub fn dependency_answer() -> i32 { return provider_answer(); }
""")
    (root / "part.vyx").write_text("module app; fn selected_answer() -> i32 { return 6; }\n")
    (root / "main.vyx").write_text("""
module app;
use provider;
extern "C" {
    fn common_answer() -> i32;
    fn named_answer() -> i32;
    fn exact_answer() -> i32;
    fn legacy_answer() -> i32;
    fn prebuilt_answer() -> i32;
}
fn main() -> i32 {
    return common_answer() + named_answer() + exact_answer() + legacy_answer()
        + dependency_answer() + selected_answer() + prebuilt_answer() + 14;
}
""")
    manifest.write_text(f"""[project]
name = "link_example"
default = "app"
libs = ["./common lib.a"]
[dependencies]
link_provider = {{ path = "provider" }}
[targets.app]
sources = ["main.vyx"]
libraries = ["legacy lib.a"]
[targets.app.systems.{system}]
sources = ["part.vyx"]
deps = ["link_provider", "vendor"]
[targets.app.systems.{other}]
sources = ["unavailable.vyx"]
deps = ["unavailable_target"]
[targets.vendor]
kind = "prebuilt"
[targets.vendor.systems.{system}]
artifact = "files/selected.a"
link_args = {json.dumps(["-L" + named_dir.as_posix()])}
[systems.{system}]
libs = ["vyx_named"]
[systems.{other}]
libs = ["./unavailable.a"]
[platforms."{host}"]
libs = ["./exact.a"]
""")
    metadata = json.loads(run("metadata"))
    main = next(package for package in metadata["packages"] if package["name"] == "link_example")
    assert main["systems"][system]["libs"] == ["vyx_named"]
    assert main["targets"]["app"]["systems"][system]["deps"] == ["link_provider", "vendor"]
    run("run", "-j2", status=42)
    warm = run("build", "-j2")
    assert "jobs executed 0" in warm and "Linking app" not in warm, warm
    archive(exact, "exact_answer", 4)
    run("run", "-j2", status=43)

    # The hook must be built for the host even when the target has a different OS.
    (root / "hook.c").write_text("""
#include <stdio.h>
#include <stdlib.h>
int common_answer(void);
int main(void) {
    const char *system = getenv("VYX_BUILD_SYSTEM");
    return system && common_answer() == 1 && puts(system) >= 0 ? 0 : 1;
}
""")
    cross = """[project]
name = "system_selection"
[targets.probe]
kind = "object"
[hooks]
post-build = ["inspect"]
"""
    cross += f'[scripts.inspect.systems.{system}]\nsources = ["hook.c"]\nlibs = ["./common lib.a"]\n'
    systems = ("windows", "linux", "macos", "android")
    for name in systems:
        (root / f"{name}.vyx").write_text(
            f"module probe; pub fn selected_for_{name}() -> i32 {{ return 42; }}\n")
        cross += f'[targets.probe.systems.{name}]\nsources = ["{name}.vyx"]\n'
    android = "aarch64-linux-android24"
    cross += f"""
[systems.android]
cpu = "invalid_cpu_for_android"
[platforms."{android}"]
cpu = "generic"
sysroot = "relative sdk"
"""
    (root / "relative sdk").mkdir()
    manifest.write_text(cross)
    for triple, name, extra in (
        ("x86_64-windows", "windows", []),
        ("x86_64-linux-gnu", "linux", []),
        ("arm64-apple-darwin23", "macos", []),
        (android, "android", []),
        ("armv7a-linux-androideabi24", "android", ["--target-cpu", "cortex-a9"]),
    ):
        log = run("build", "--triplet", triple, "--artifact-file", receipt, *extra)
        assert name in log.splitlines(), log
        artifact = Path(receipt.read_text().strip())
        data = artifact.read_bytes()
        assert ("selected_for_" + name).encode() in data, (triple, artifact)
        assert all(("selected_for_" + other).encode() not in data for other in systems if other != name)

    assert "missing sources for probe on freebsd" in run(
        "build", "--triplet", "x86_64-unknown-freebsd14", status=1)
    for change, diagnostic in (
        ('[systems.android]\nlibs = [1]', "expected string array for libs"),
        ('[systems.android]\nlibs = ["-pthread"]', "invalid library in libs"),
        ('[systems.android]\nlibs = [""]', "empty library in libs"),
        ('[systems.android]\nunknown = "value"', "unknown manifest field: unknown"),
    ):
        manifest.write_text(cross.replace("[systems.android]", change))
        assert diagnostic in run("metadata", status=1)

    archive(named_dir / "libwasm_probe.a", "wasm_answer", 42, "wasm32-unknown-unknown")
    (root / "web_support.vyx").write_text("""
module web_support;
extern "C" { fn wasm_answer() -> i32; }
pub fn answer() -> i32 { return wasm_answer(); }
""")
    (root / "web.vyx").write_text("module web; use web_support; pub fn result() -> i32 { return answer(); }\n")
    manifest.write_text(f"""[project]
name = "system_wasm"
[targets.support]
kind = "static"
sources = ["web_support.vyx"]
[targets.support.systems.wasm]
libs = ["wasm_probe"]
link_args = {json.dumps(["-L" + named_dir.as_posix()])}
[targets.web]
kind = "wasm"
sources = ["web.vyx"]
deps = ["support"]
""")
    run("build", "--target", "web", "--artifact-file", receipt)
    wasm = Path(receipt.read_text().strip())
    assert wasm.read_bytes()[:8] == b"\0asm\1\0\0\0"
    node = shutil.which("node")
    if node:
        subprocess.run([node, "-e", """
const wasm = require('fs').readFileSync(process.argv[1]);
const instance = new WebAssembly.Instance(new WebAssembly.Module(wasm));
if (instance.exports._ZN3web6resultEv() !== 42) process.exit(1);
""", wasm], check=True, env=env)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ("compiler", "clang", "ar", "cmake", "ninja"):
        parser.add_argument("--" + tool, required=True)
    with tempfile.TemporaryDirectory(prefix="vyx system profiles ") as tmp:
        verify(parser.parse_args(), Path(tmp))
