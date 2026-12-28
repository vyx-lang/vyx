"""Build/verify a private Windows LLDB runtime for a Vyx SDK.

The caller supplies an already verified, statically extracted LLVM release
and a compatible Python distribution. No installation, PATH mutation, or
network access occurs here. Never copy Python site-packages from a user's
installation. The SDK owns its debugger files and explicit provenance.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct


MANIFEST = "bundle-manifest.json"
LLVM_FILES = ("lldb-dap.exe", "liblldb.dll", "lldb-server.exe", "lldb-argdumper.exe", "lldb.exe")
PYTHON_FILES = ("python3.dll", "python.exe", "pythonw.exe", "vcruntime140.dll", "vcruntime140_1.dll")
MACHINES = {0x8664: "windows-x86_64", 0xAA64: "windows-arm64"}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def machine(path):
    with path.open("rb") as f:
        head = f.read(64)
        if len(head) != 64 or head[:2] != b"MZ":
            raise ValueError(f"not a Windows PE: {path}")
        off = struct.unpack_from("<I", head, 60)[0]
        f.seek(off)
        pe = f.read(6)
        if len(pe) != 6 or pe[:4] != b"PE\0\0":
            raise ValueError(f"invalid Windows PE: {path}")
        return struct.unpack_from("<H", pe, 4)[0]


def regular(path, root):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError(f"not a regular contained input: {path}")
    return path


def copy(source, target, root):
    regular(source, root)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def copy_tree(source, target, root, skip=()):
    if not source.is_dir() or source.is_symlink() or not source.resolve().is_relative_to(root):
        raise ValueError(f"invalid contained tree: {source}")
    for item in sorted(source.iterdir()):
        if item.name in skip or item.suffix in (".pyc", ".pyo"):
            continue
        if item.is_symlink():
            raise ValueError(f"symlink in bundled runtime: {item}")
        dest = target / item.name
        if item.is_dir():
            copy_tree(item, dest, root, skip)
        else:
            copy(item, dest, root)


def files(root):
    contents = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"symlink in debugger bundle: {path}")
        if path.is_dir():
            continue
        relative = path.relative_to(root).as_posix()
        if relative == MANIFEST:
            continue
        regular(path, root)
        contents[relative] = {"bytes": path.stat().st_size, "sha256": sha(path)}
    return contents


def verify(root):
    root = Path(root).resolve(strict=True)
    doc = json.loads(regular(root / MANIFEST, root).read_text(encoding="utf-8"))
    if doc.get("schema") != 1 or doc.get("host") not in MACHINES.values():
        raise ValueError("unsupported debugger bundle manifest")
    if not doc.get("llvm_asset_sha256") or not doc.get("python_version"):
        raise ValueError("debugger bundle provenance is missing")
    if files(root) != doc.get("files"):
        raise ValueError("debugger bundle inventory or hashes differ")
    expected = next(k for k, v in MACHINES.items() if v == doc["host"])
    for name in LLVM_FILES:
        if machine(regular(root / "bin" / name, root)) != expected:
            raise ValueError(f"wrong debugger architecture: {name}")
    dll = doc["python_dll"]
    if not dll.startswith("python3") or not dll.endswith(".dll") or not dll[6:-4].isdigit():
        raise ValueError("invalid Python ABI basename")
    if machine(regular(root / "python" / dll, root)) != expected:
        raise ValueError("Python ABI architecture mismatch")
    if not ((root / "python/Lib/encodings/__init__.py").is_file() or (root / "python" / (dll[:-4] + ".zip")).is_file()):
        raise ValueError("private Python standard library is missing")
    return doc


def build(args):
    llvm = args.llvm_root.resolve(strict=True)
    py = args.python_root.resolve(strict=True)
    asset = args.llvm_asset.resolve(strict=True)
    if sha(asset) != args.llvm_sha256.lower():
        raise ValueError("LLVM release asset SHA-256 mismatch")
    if not args.python_dll.startswith("python3") or not args.python_dll.endswith(".dll") or not args.python_dll[6:-4].isdigit():
        raise ValueError("expected an exact pythonXY.dll ABI")
    expected = machine(llvm / "bin/lldb-dap.exe")
    if expected not in MACHINES or machine(py / args.python_dll) != expected:
        raise ValueError("debugger and Python architecture differ")
    out = args.output.absolute()
    out.mkdir(parents=True, exist_ok=False)
    for name in LLVM_FILES:
        copy(llvm / "bin" / name, out / "bin" / name, llvm)
    modules = llvm / "lib/site-packages/lldb"
    if modules.is_dir():
        copy_tree(modules, out / "lib/site-packages/lldb", llvm, {"__pycache__"})
    copy(args.llvm_license.resolve(strict=True), out / "licenses/LLVM-LICENSE.txt", args.llvm_license.resolve().parent)
    for name in (args.python_dll, *PYTHON_FILES, args.python_dll[:-4] + ".zip", args.python_dll[:-4] + "._pth"):
        source = py / name
        if source.exists():
            copy(source, out / "python" / name, py)
    for name in ("Lib", "DLLs"):
        source = py / name
        if source.is_dir():
            copy_tree(source, out / "python" / name, py, {"site-packages", "__pycache__", "test", "tests"})
    license_file = next((py / n for n in ("LICENSE.txt", "LICENSE") if (py / n).is_file()), None)
    if license_file is None:
        raise ValueError("Python distribution license is missing")
    copy(license_file, out / "licenses/PYTHON-LICENSE.txt", py)
    doc = {"schema": 1, "host": MACHINES[expected], "llvm_release": args.llvm_release,
           "llvm_asset": asset.name, "llvm_asset_sha256": args.llvm_sha256.lower(),
           "llvm_source": args.llvm_url, "python_version": args.python_version,
           "python_dll": args.python_dll, "files": files(out.resolve())}
    (out / MANIFEST).write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    verify(out)
    print(f"Verified private {doc['host']} LLDB {doc['llvm_release']} + Python {doc['python_version']}: {len(doc['files'])} files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_subparsers(dest="operation", required=True)
    check = group.add_parser("verify")
    check.add_argument("directory", type=Path)
    create = group.add_parser("build")
    for key in ("llvm-root", "python-root", "output", "llvm-asset", "llvm-license"):
        create.add_argument("--" + key, required=True, type=Path)
    for key in ("llvm-sha256", "llvm-url", "llvm-release", "python-version", "python-dll"):
        create.add_argument("--" + key, required=True)
    args = parser.parse_args()
    if args.operation == "build":
        build(args)
    else:
        data = verify(args.directory)
        print(f"Verified {data['host']} private debugger bundle: {len(data['files'])} files")
