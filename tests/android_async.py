"""Link the SDK async client for Android's four NDK ABIs; optionally run it on adb."""
import argparse
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import tempfile
import uuid

import portable_tasks

TESTS = Path(__file__).resolve().parent
TARGETS = {
    "arm64-v8a": ("aarch64-linux-android24", 183),
    "armeabi-v7a": ("armv7a-linux-androideabi24", 40),
    "x86_64": ("x86_64-linux-android24", 62),
    "x86": ("i686-linux-android24", 3),
}


def run_on_device(adb, program, expected, libraries=(), args=()):
    directory = "/data/local/tmp/vyx-async-" + uuid.uuid4().hex
    subprocess.run([*adb, "shell", "mkdir", directory], check=True)
    files = [program, *libraries]
    try:
        for file in files:
            subprocess.run([*adb, "push", file, directory + "/"], check=True)
        remote = directory + "/" + program.name
        subprocess.run([*adb, "shell", "chmod", "700", remote], check=True)
        command = f"cd {shlex.quote(directory)} && exec " + shlex.join([remote, *args])
        result = subprocess.run([*adb, "shell", command], timeout=30)
        if result.returncode != expected:
            raise AssertionError(f"{program.name} returned {result.returncode}, expected {expected}")
    finally:
        subprocess.run([*adb, "shell", "rm", "-f", *(directory + "/" + f.name for f in files)], check=True)
        subprocess.run([*adb, "shell", "rmdir", directory], check=True)


def verify(compiler, ndk, serial, root):
    host = platform.system().lower() + "-x86_64"
    clang = ndk / "toolchains" / "llvm" / "prebuilt" / host / "bin" / ("clang.exe" if os.name == "nt" else "clang")
    env = dict(os.environ, VYX_CLANG=str(clang.resolve(strict=True)), VYX_STDLIB=str(TESTS.parent / "stdlib"))
    env.update(VYX_MLIR_OPT=str(root / "unavailable-mlir-opt"), VYX_MLIR_TRANSLATE=str(root / "unavailable-mlir-translate"))
    shutil.copyfile(TESTS / "stdlib_tasks.vyx", root / "suite.vyx")
    shutil.copyfile(TESTS / "stdlib_parallel_tasks.vyx", root / "workers.vyx")
    shutil.copyfile(TESTS / "stdlib_io.vyx", root / "io.vyx")
    (root / "native-probe.c").write_text(
        (TESTS / "async_runtime.c").read_text(encoding="utf-8").replace(
            '#include "../runtime/async.h"',
            '#include "' + (TESTS.parent / "runtime" / "async.h").as_posix() + '"'),
        encoding="utf-8")
    (root / "provider.vyx").write_text("""module android.provider; use std.tasks;
pub async fn delayedValue(n: i32) -> i32 { await delay(1); return n + 1; }
""", encoding="utf-8")
    (root / "client.vyx").write_text("""module android.client; use std.tasks; use android.provider;
fn main() -> i32 { return await delayedValue(41); }
""", encoding="utf-8")
    (root / "streams.vyx").write_text('module android.streams;\n'
                                    'fn main() -> i32 { print("legacy android streams\\n"); return 42; }\n',
                                    encoding="utf-8")
    (root / "Vyx.toml").write_text("""[project]
name = "android_client"
default = "client"
[dependencies]
scheduler = "std:tasks"
io_sdk = "std:io"
collections = "std:collections"
[targets.client]
sources = ["client.vyx"]
deps = ["scheduler", "provider"]
[targets.provider]
kind = "shared"
sources = ["provider.vyx"]
link_args = ["-Wl,--no-undefined"]
deps = ["scheduler"]
[targets.suite]
sources = ["suite.vyx"]
deps = ["scheduler"]
[targets.workers]
sources = ["workers.vyx"]
deps = ["scheduler"]
[targets.streams]
sources = ["streams.vyx"]
[targets.io]
sources = ["io.vyx"]
deps = ["io_sdk", "collections", "scheduler"]
[targets.native-probe]
sources = ["native-probe.c"]
libs = ["m"]
""", encoding="utf-8")

    device_abis = set()
    if serial:
        adb = ["adb", "-s", serial]
        device_abis = set(subprocess.check_output(
            [*adb, "shell", "getprop", "ro.product.cpu.abilist"], text=True).strip().split(","))
        if not device_abis.intersection(TARGETS):
            raise ValueError(f"No compatible ABI on {serial}: {device_abis}")

    portable = root / "portable"
    portable_tasks.prepare(portable)
    receipt = root / "artifact.txt"
    for abi, (target, machine) in TARGETS.items():
        products = {}
        for name in ("client", "suite", "workers", "native-probe", "io"):
            subprocess.run([compiler, "build", "--target", name, "--triplet", target, "--artifact-file", receipt],
                           check=True, env=env, cwd=root)
            products[name] = Path(receipt.read_text().strip())
        products["portable_workers"] = portable_tasks.build(compiler, portable, env, target)
        provider = products["client"].with_name("libprovider.so")
        for file in (*products.values(), provider):
            with file.open("rb") as binary:
                header = binary.read(20)
            if header[:4] != b"\x7fELF" or int.from_bytes(header[18:20], "little") != machine:
                raise AssertionError(f"Wrong ELF architecture in {file} for {target}")

        if abi in device_abis:
            run_on_device(adb, products["native-probe"], 0)
            run_on_device(adb, products["suite"], 42)
            # The bare NDK fixture deliberately has no optional parallel shared runtime.
            run_on_device(adb, products["workers"], 43)
            run_on_device(adb, products["portable_workers"], 42)
            run_on_device(adb, products["client"], 42, [provider])
            run_on_device(adb, products["io"], 42, args=("测试参数",))

    for abi in ("armeabi-v7a", "arm64-v8a"):
        target = TARGETS[abi][0][:-2] + "21"
        subprocess.run([compiler, "build", "--target", "streams", "--triplet", target, "--artifact-file", receipt],
                       check=True, env=env, cwd=root)
        if abi in device_abis:
            run_on_device(adb, Path(receipt.read_text().strip()), 42)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--ndk", required=True, type=Path)
    parser.add_argument("--serial", help="adb device for native execution (Android API 24+)")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-android-") as tmp:
        verify(args.compiler.resolve(strict=True), args.ndk.resolve(strict=True), args.serial, Path(tmp))
