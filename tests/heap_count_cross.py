"""Counted typed heap pointer interoperability and actual target objects."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from artifact_report_paths import artifact_relative_path, verify_artifact_report_paths

C_SOURCE=r"""
/* Synchronous raw ABI contract: no retained pointer, all indices in bounds. */
int edit_heap(int *p, __SIZE_TYPE__ count) {
    if (count != 9) return -1;
    int sum=p[0]+p[1]+p[count-1];
    p[1]=23;
    p[count-1]=42;
    return sum;
}
"""
VYX_SOURCE=r"""
module counted;
extern "C" {
    fn edit_heap(p:*i32,count:usize)->i32;
    fn memset(p:rawptr,value:i32,size:usize)->rawptr;
}
fn make(n:usize)->*i32 {return new::<i32>(7,count:n);}
fn main()->i32 {
    let n=9usize;
    let p=make(n);
    if(edit_heap(p,n)!=21 || p[0]!=7 || p[1]!=23 || p[8]!=42 || p[7]!=7){return 1;}
    if(ptr_read(ptr_offset(p,8usize))!=42){return 2;}
    delete(p);
    let bytes=new::<u8>(count:16);
    // Real libc writes an interior subrange. The caller retains ownership
    // and explicitly guarantees the exact five-byte capacity for memset.
    memset(ptr_offset(bytes,3usize) as rawptr, 91, 5usize);
    var i=0usize;while(i<16){
        let expected=if(i>=3usize&&i<8usize){91u8}else{0u8};
        if(bytes[i]!=expected){return 3;}i+=1;
    }
    delete(bytes);return 42;
}
"""

STATIC_REJECTIONS={
    "count_width":"module overflow_count; pub fn invalid()->void {let p=new::<u8>(count:4294967296u64);delete(p);}",
    "count_times_size":"module overflow_product; pub fn invalid()->void {let p=new::<i32>(count:1073741824u64);delete(p);}",
    "array_element_product":"module overflow_array; pub fn invalid()->void {let p=new::<[i32;2]>(count:536870912u64);delete(p);}",
    "wide_count_width":"module wide_overflow; pub fn invalid()->void {let p=new::<u8>(count:4294967296u128);delete(p);}",
    "release_tail_overflow":"module overflow_tail; pub fn invalid()->void {let p=new::<u8>(count:4294967295u64);delete(p);}",
}


def verify(compiler,clang,root):
    env=dict(os.environ,VYX_CLANG=str(clang),VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1")
    env["TEMP"]=env["TMP"]=env["TMPDIR"]=str(root)
    report={"host":[],"cross":[],"static_32bit_rejections":[]}

    def invoke(*args,cwd=root):
        return subprocess.run(list(map(str,args)),cwd=cwd,env=env,text=True,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)

    def run(*args,cwd=root,expected=0):
        p=invoke(*args,cwd=cwd)
        assert p.returncode==expected,(args,p.returncode,p.stdout)
        return p.stdout

    src=root/"counted.vyx";src.write_text(VYX_SOURCE,encoding="utf-8")
    csrc=root/"provider.c";csrc.write_text(C_SOURCE,encoding="utf-8")
    hostobj=root/("provider.obj" if os.name=="nt" else "provider.o")
    run(clang,"-O2","-c",csrc,"-o",hostobj)
    for level in ("-O0","-O2"):
        exe=root/("host-"+level[1:]+(".exe" if os.name=="nt" else ""))
        run(compiler,src,"--jobs","1",level,"--emit=exe","--link-obj",hostobj,"-o",exe)
        run(exe,expected=42)
        report["host"].append({"level":level,"exit":42,"sha256":hashlib.sha256(exe.read_bytes()).hexdigest()})

    (root/"Vyx.toml").write_text('[project]\nname="heap_count_cross"\ndefault="probe"\n[targets.probe]\nkind="object"\nsources=["counted.vyx"]\n',encoding="utf-8")
    cross=[("x86_64-unknown-linux-gnu",62,2),("aarch64-unknown-linux-gnu",183,2),
           ("i686-unknown-linux-gnu",3,1)]
    if re.search(r"(?m)^\s*wasm32\s+-",run(clang,"--print-targets")):
        cross.append(("wasm32-unknown-unknown",None,None))
    else:
        print("Wasm32 object checks skipped: selected clang has no wasm32 backend")
    for triple,machine,elf_class in cross:
        receipt=root/(triple+".receipt")
        run(compiler,"build","--target","probe","--triplet",triple,"--jobs","1","-O2","--artifact-file",receipt)
        vx=Path(receipt.read_text(encoding="utf-8").strip());assert vx.is_absolute() and vx.is_file(),(triple,vx)
        co=root/(triple+"-c.o");run(clang,"--target="+triple,"-ffreestanding","-O2","-c",csrc,"-o",co)
        for obj in (vx,co):
            relative=artifact_relative_path(obj,root)
            blob=obj.read_bytes()
            if machine is None:
                assert blob.startswith(b"\x00asm\x01\x00\x00\x00") and b"linking" in blob,(triple,obj,blob[:24])
            else:
                assert blob[:6]==b"\x7fELF"+bytes([elf_class,1]) and struct.unpack_from("<HH",blob,16)==(1,machine),(triple,obj,blob[:24])
            report["cross"].append({"triple":triple,"object":str(relative),"size":len(blob),
                                    "machine":machine,"elf_class":elf_class,"first24":blob[:24].hex(),"sha256":hashlib.sha256(blob).hexdigest()})

    # Actual 32-bit target checking, not host-width constants. A good object
    # for the same i686 target was built above, so missing target support
    # cannot masquerade as an overflow diagnostic.
    for name,source in STATIC_REJECTIONS.items():
        case=root/name;case.mkdir();(case/"invalid.vyx").write_text(source,encoding="utf-8")
        (case/"Vyx.toml").write_text('[project]\nname="heap_count_guard"\ndefault="probe"\n[targets.probe]\nkind="object"\nsources=["invalid.vyx"]\n',encoding="utf-8")
        receipt=case/"unexpected.receipt"
        failed=invoke(compiler,"build","--target","probe","--triplet","i686-unknown-linux-gnu","--jobs","1","--artifact-file",receipt,cwd=case)
        assert failed.returncode!=0 and "error[" in failed.stdout and re.search(r"heap.*(count|size|overflow|range)|count.*(range|overflow)|allocation.*(size|overflow)|layout exceeds target usize|implicit integer conversion exceeds target range",failed.stdout,re.I),(name,failed.returncode,failed.stdout)
        assert not receipt.exists() and "invalid buffer handle" not in failed.stdout,(name,failed.stdout)
        report["static_32bit_rejections"].append({"case":name,"diagnostic":failed.stdout})

    (root/"acceptance.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(f"Counted heap FFI: 2 native executions, {len(report['cross'])} actual cross objects, {len(STATIC_REJECTIONS)} 32-bit static overflow rejections PASS")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler",required=True,type=Path)
    parser.add_argument("--clang",required=True,type=Path)
    parser.add_argument("--work",type=Path)
    args=parser.parse_args()
    verify_artifact_report_paths()
    if args.work:
        root=args.work.resolve();root.mkdir(parents=True,exist_ok=False)
        verify(args.compiler.resolve(),args.clang.resolve(),root)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx-heap-count-cross-") as tmp:
            verify(args.compiler.resolve(),args.clang.resolve(),Path(tmp))
