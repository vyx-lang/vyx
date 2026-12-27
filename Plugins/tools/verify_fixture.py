"""Exercise the real Vyx project used by every editor integration.

Uses an isolated copy and does not install IDE extensions. Put Clang, CMake
and Ninja on PATH (and MSVC host tools on Windows) before running it.
"""
from __future__ import annotations
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def command(exe, cwd, *argv):
    call=[str(exe),*argv]
    print("RUN",*argv,flush=True)
    result=subprocess.run(call,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          check=False,timeout=180)
    print(result.stdout.decode("utf-8",errors="replace"),end="")
    if result.returncode:
        raise RuntimeError(f"{argv[0]} returned {result.returncode}")
    return result.stdout


def source_hash(root):
    paths=[root/"Vyx.toml",*sorted((root/"src").glob("*.vyx"))]
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def run(exe, root):
    original=Path(__file__).resolve().parents[1]/"examples"/"hello-vyx"
    fixture=root/"hello-vyx"
    shutil.copytree(original,fixture,ignore=shutil.ignore_patterns(".vyx",".idea",".vscode",".vs","debug-artifact.txt"))
    before=source_hash(fixture)
    command(exe,fixture,"version")
    command(exe,fixture,"check","-j2")
    command(exe,fixture,"fmt","--check")
    result=command(exe,fixture,"test","-j2")
    if b"1 passed, 0 failed" not in result:raise RuntimeError("Actual math test did not pass")
    command(exe,fixture,"build","--debug","-j2","--artifact-file","debug-artifact.txt")
    binary=Path((fixture/"debug-artifact.txt").read_text(encoding="utf-8").strip())
    if not binary.is_absolute():binary=fixture/binary
    if not binary.is_file():raise RuntimeError("Actual debug program is absent")
    if os.name=="nt":
        pdb=next((p for p in (binary.with_suffix(".pdb"),Path(str(binary)+".pdb"))
                  if p.is_file() and p.stat().st_size>0),None)
        if pdb is None or not pdb.read_bytes()[:32].startswith(b"Microsoft C/C++ MSF"):
            raise RuntimeError("Actual PDB was not found")
        print("PDB bytes:",pdb.stat().st_size)
    elif sys.platform=="darwin":
        dsym=Path(str(binary)+".dSYM")/"Contents"/"Resources"/"DWARF"/binary.name
        if not dsym.is_file() or dsym.stat().st_size<=0:raise RuntimeError("Actual dSYM was not found")
    else:
        if b".debug_info" not in binary.read_bytes():raise RuntimeError("ELF has no native DWARF info")
    result=command(exe,fixture,"run","-j2")
    if b"Vyx editor project: 45" not in result:raise RuntimeError("Unexpected execution output")
    if source_hash(fixture)!=before or source_hash(original)!=before:raise RuntimeError("Source fixture changed")
    print("Actual formatter/check/test/debug information/run passed; original source hashes unchanged.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler",type=Path,required=True)
    parser.add_argument("--work-parent",type=Path,help="Existing isolated build directory, optional")
    args=parser.parse_args()
    compiler=args.compiler.resolve()
    if not compiler.is_file():parser.error("Compiler path must identify a real executable")
    with tempfile.TemporaryDirectory(prefix="vyx-editor-",dir=args.work_parent) as tmp:
        run(compiler,Path(tmp))
