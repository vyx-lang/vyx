"""Freestanding CPU targets built by the native project driver (no CMake/Ninja)."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

def verify(compiler, root):
    (root/"Vyx.toml").write_text(
        "[project]\nname=\"native_cross\"\ndefault=\"probe\"\n"
        "[targets.probe]\nkind=\"object\"\nsources=[\"probe.vyx\"]\n"
        "[targets.archive]\nkind=\"static\"\nsources=[\"archive.vyx\"]\n", encoding="utf-8")
    (root/"probe.vyx").write_text("module cpu.probe;pub fn pointer_bytes()->usize{return sizeof::<usize>();}",encoding="utf-8")
    (root/"archive.vyx").write_text("module cpu.archive;pub fn value(n:i32)->i32{return n+1;}",encoding="utf-8")
    env=dict(os.environ,VYX_PROJECT_ENGINE="native",VYX_CMAKE=str(root/"forbidden-cmake"),
             VYX_NINJA=str(root/"forbidden-ninja"))
    receipt=root/"product.txt"
    def call(*args):
        result=subprocess.run([compiler,str(args[0]),"--verbose",*map(str,args[1:])],cwd=root,env=env,
                              capture_output=True,text=True,timeout=120)
        msg=result.stdout+result.stderr
        assert result.returncode==0,(args,msg)
        assert "backend=native" in msg and "legacy-cmake" not in msg and "CMake Error" not in msg and "ninja:" not in msg,msg
        return msg
    expected=[
        ("x86_64-unknown-linux-gnu",b"\x7fELF\x02",18,b"\x3e\x00"),
        ("aarch64-unknown-linux-gnu",b"\x7fELF\x02",18,b"\xb7\x00"),
        ("aarch64-linux-android24",b"\x7fELF\x02",18,b"\xb7\x00"),
        ("x86_64-apple-darwin",b"\xcf\xfa\xed\xfe",4,b"\x07\x00\x00\x01"),
        ("arm64-apple-darwin",b"\xcf\xfa\xed\xfe",4,b"\x0c\x00\x00\x01"),
        ("arm64-apple-macos12",b"\xcf\xfa\xed\xfe",4,b"\x0c\x00\x00\x01"),
        ("x86_64-pc-windows-msvc",b"\x64\x86",0,b"\x64\x86"),
    ]
    for triple,magic,off,machine in expected:
        call("build","--target","probe","--triplet",triple,"--artifact-file",receipt,"-j2")
        path=Path(receipt.read_text(encoding="utf-8").strip())
        data=path.read_bytes()
        assert data.startswith(magic) and data[off:off+len(machine)]==machine,(triple,path,data[:24].hex())
        previous=path.stat().st_mtime_ns
        call("build","--backend","probe@"+triple,"--artifact-file",receipt,"-j2")
        assert Path(receipt.read_text().strip())==path and path.stat().st_mtime_ns==previous
        print(triple, path.suffix, len(data), data[:20].hex())
    call("build","--target","archive","--triplet","aarch64-unknown-linux-gnu","--artifact-file",receipt,"-j2")
    assert Path(receipt.read_text().strip()).read_bytes().startswith(b"!<arch>\n")
    call("check","--target","probe","--triplet","aarch64-unknown-linux-gnu","-j2")
    print("Native CPU objects: seven target selections and machine formats, archive, check and warm reuse: PASS")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--compiler",type=Path,required=True)
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-native-cross-") as d:verify(args.compiler.resolve(),Path(d))
