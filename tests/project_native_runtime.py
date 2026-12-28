"""Real native cross-target runtime: Android NDK contexts, ABI facts and links."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import tempfile

def elf(path, machine, elf_class, kind, interpreter=None):
    data=path.read_bytes()
    assert data[:6]==b"\x7fELF"+bytes((elf_class,1)),(path,data[:24].hex())
    assert struct.unpack_from("<HH",data,16)==(kind,machine),(path,data[:24].hex())
    if interpreter is not None:
        if elf_class==2:
            phoff=struct.unpack_from("<Q",data,32)[0]
            phentsize,phnum=struct.unpack_from("<HH",data,54)
        else:
            phoff=struct.unpack_from("<I",data,28)[0]
            phentsize,phnum=struct.unpack_from("<HH",data,42)
        assert any(struct.unpack_from("<I",data,phoff+i*phentsize)[0]==3
                   for i in range(phnum))==interpreter,path

def verify(args, root):
    host_tag=platform.system().lower()+"-x86_64"
    toolchain=args.ndk/"toolchains/llvm/prebuilt"/host_tag
    exe=".exe" if os.name=="nt" else ""
    clang=toolchain/"bin"/("clang"+exe)
    archiver=toolchain/"bin"/("llvm-ar"+exe)
    nm=toolchain/"bin"/("llvm-nm"+exe)
    for f in (clang,archiver,nm):
        assert f.is_file(),f
    sysroot=toolchain/"sysroot"
    assert sysroot.is_dir(),sysroot

    config=('[project]\nname="native_target_runtime"\ndefault="app"\n'
            '[targets.app]\nkind="exe"\nsources=["app.vyx"]\n'
            '[targets.provider]\nkind="shared"\nsources=["provider.vyx"]\n'
            '[systems.android]\n')
    for field,value in (("clang",clang),("archiver",archiver),("sysroot",sysroot)):
        config+=f"{field}={json.dumps(value.as_posix())}\n"
    (root/"Vyx.toml").write_text(config,encoding="utf-8")
    # Force both scheduler/context and application string/heap runtime into
    # the final products, rather than demonstrating an empty archive link.
    body=('extern "C" {fn vyx_async_deadline(ms:u64)->u64;} '
          'fn work()->i32{let s=String::from("vyx");'
          'if(vyx_async_deadline(10u64)==0u64){return 1;}'
          'return s.len() as i32 + 39;}')
    (root/"app.vyx").write_text("module app; "+body+" fn main()->i32{return work();}",encoding="utf-8")
    (root/"provider.vyx").write_text("module provider; "+body+' export "C" {fn answer()->i32{return work();}}',encoding="utf-8")

    env=dict(os.environ,VYX_PROJECT_ENGINE="native",VYX_CMAKE=str(root/"forbidden-cmake"),
             VYX_NINJA=str(root/"forbidden-ninja"),VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1")
    if args.runner:env["VYX_JOBS_RUNNER"]=str(args.runner.resolve())
    receipt=root/"artifact.txt"
    expected={
        "aarch64-linux-android24":(183,2,64,65536,False),
        "armv7a-linux-androideabi21":(40,1,32,0,True),
    }
    triples=args.triplet or list(expected)
    def build(target,triple):
        call=[str(args.compiler),"build","--verbose","--target",target,"--triplet",triple,
              "--artifact-file",str(receipt),"-j2"]
        p=subprocess.run(call,cwd=root,env=env,text=True,capture_output=True,timeout=600)
        log=p.stdout+p.stderr
        assert p.returncode==0,(call,log)
        assert "backend=native" in log and "legacy-cmake" not in log and "CMake Error" not in log and "ninja:" not in log,log
        return Path(receipt.read_text(encoding="utf-8").strip()),log

    for triple in triples:
        machine,klass,width,shadow,old_api=expected[triple]
        app,log=build("app",triple)
        assert "Probing target runtime ABI" in log and "Archiving native target runtime" in log,log
        elf(app,machine,klass,3,True)
        # The product is under <work>/out and the generated runtime is a
        # sibling. Every actual archive member must be a target object.
        runtime=app.parent.parent/"target-runtime"
        layout=(runtime/"async-layout.vyx").read_text(encoding="utf-8")
        assert f"type AsyncTimeSeconds = i{width};" in layout,layout
        assert f"const SHADOW_STACK_SIZE: u64 = {shadow};" in layout,layout
        archive=runtime/"libvyx_target_runtime.a"
        assert archive.read_bytes().startswith(b"!<arch>\n"),archive
        members=subprocess.check_output([str(archiver),"t",str(archive)],text=True).splitlines()
        expected_members={"async.o","async-platform.o","memory.o","panic.o","streams.o","text.o","heap.o","console.o","statics.o"}
        assert set(members)==expected_members and len(members)==len(expected_members),members
        for member in members:elf(runtime/member,machine,klass,1)
        streams=subprocess.check_output([str(nm),"--undefined-only",str(runtime/"streams.o")],text=True)
        assert ("__sF" in streams)==old_api,(triple,streams)
        archive_time=archive.stat().st_mtime_ns
        app_time=app.stat().st_mtime_ns
        # Header depfile snapshots first become available after the cold run.
        # A second run may therefore refresh the probe once. Third is hot.
        build("app",triple)
        hot,log=build("app",triple)
        assert hot==app and archive.stat().st_mtime_ns==archive_time and app.stat().st_mtime_ns==app_time,log
        # Verbose cache rows contain their original action labels; they
        # must not be mistaken for newly executed build jobs.
        cached = [line for line in log.splitlines() if re.match(r"^\[\d+/\d+\] Cache\b", line)]
        executed = "\n".join(line for line in log.splitlines() if line not in cached)
        assert "Compiling target runtime" not in executed and "Archiving native target runtime" not in executed,log
        assert any("Compiling target runtime" in line for line in cached),log
        assert any("Archiving native target runtime" in line for line in cached),log
        shared,log=build("provider",triple)
        elf(shared,machine,klass,3,False)
        symbols=subprocess.check_output([str(nm),"-D","--defined-only",str(shared)],text=True)
        assert any(row.split()[-1]=="answer" for row in symbols.splitlines() if row.split()),symbols
        print(f"{triple}: executable {app.stat().st_size} bytes; shared {shared.stat().st_size} bytes; {len(members)} runtime objects; time {width}-bit; old streams={old_api}")
    print("Native cross-runtime Android executable/shared, real ELF machine and context archive, no CMake/Ninja: PASS")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler",type=Path,required=True)
    p.add_argument("--ndk",type=Path,required=True)
    p.add_argument("--runner",type=Path)
    p.add_argument("--triplet",action="append",choices=("aarch64-linux-android24","armv7a-linux-androideabi21"))
    args=p.parse_args()
    args.compiler=args.compiler.resolve()
    args.ndk=args.ndk.resolve()
    with tempfile.TemporaryDirectory(prefix="vyx native cross runtime ") as d:verify(args,Path(d))
