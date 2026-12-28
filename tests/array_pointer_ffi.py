"""Array decay against a real native C ABI; independently checked cross objects."""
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

C_SOURCE = r"""
/* The caller owns all three elements for the synchronous call. No C
   function retains pointers; every index is within its supplied array. */
int edit_three(int *p) {
    int before = p[0] + p[1] + p[2];
    p[1] += 10;
    return before;
}
int edit_rows(int (*p)[2]) {
    int before = p[0][1] + p[1][0];
    p[1][0] += 6;
    return before;
}
"""

VYX_SOURCE = r"""
module ffi;
extern "C" {
    fn edit_three(p:*i32)->i32;
    fn edit_rows(p:*[i32;2])->i32;
}
struct Holder { guard:i32, items:[i32;3], tail:i32 }
fn borrowed_sum(a:&[i32;2])->i32 {
    let p:*i32=a;
    return p[0]+p[1];
}
fn main()->i32 {
    // The raw ABI may read/write its live mutable caller storage.
    var named:[i32;3]=[1,2,3];
    if(edit_three(named)!=6 || named[0]!=1 || named[1]!=12 || named[2]!=3){return 1;}
    var explicit_arr:[i32;3]=[4,5,6];
    let p=explicit_arr as *i32;
    if(edit_three(p)!=15 || explicit_arr[0]!=4 || explicit_arr[1]!=15 || explicit_arr[2]!=6){return 2;}
    // A materialized literal owns the storage through the pointer binding.
    let literal=[7,8,9] as *i32;
    if(edit_three(literal)!=24 || literal[0]!=7 || literal[1]!=18 || literal[2]!=9){return 3;}
    if(edit_three([10,11,12])!=33){return 4;}
    // One rank only: the C declaration uses a pointer to two-element rows.
    var grid:[[i32;2];2]=[[1,2],[3,4]];
    let rows:*[i32;2]=grid;
    if(edit_rows(rows)!=5 || grid[0][0]!=1 || grid[0][1]!=2 || grid[1][0]!=9 || grid[1][1]!=4){return 5;}
    // A projected array is the record's real storage, not a temporary copy.
    var holder=Holder{guard:31,items:[13,14,15],tail:37};
    let field:*i32=holder.items;
    if(edit_three(field)!=42 || holder.items[0]!=13 || holder.items[1]!=24 || holder.items[2]!=15 || holder.guard!=31 || holder.tail!=37){return 6;}
    var explicit_holder=Holder{guard:41,items:[2,3,4],tail:43};
    let explicit_field=explicit_holder.items as *i32;
    if(edit_three(explicit_field)!=9 || explicit_holder.items[1]!=13 || explicit_holder.guard!=41 || explicit_holder.tail!=43){return 9;}
    let shared:[i32;2]=[19,23];
    if(borrowed_sum(&shared)!=42){return 7;}
    // Existing explicit raw address API remains available.
    var old:[i32;3]=[16,17,18];
    let old_pointer=ptr_from_ref(&mut old[0]);
    if(edit_three(old_pointer)!=51 || old[0]!=16 || old[1]!=27 || old[2]!=18){return 8;}
    return 42;
}
"""

NEGATIVE = {
    "shared_direct_ffi": ('extern "C" {fn edit_three(p:*i32)->i32;} fn bad()->i32 {let a=[1,2,3];return edit_three(a);}', r"shared|opaque|native|write|immutable"),
    "shared_cast_write": ('fn bad()->void {let a=[1,2,3];let p=a as *i32; p[1]=9;}', r"shared|immutable|write"),
    "shared_projected_ffi": ('extern "C" {fn edit_three(p:*i32)->i32;} struct Holder {items:[i32;3]} fn bad()->i32 {let h=Holder{items:[1,2,3]};return edit_three(h.items);}', r"shared|opaque|native|write|immutable"),
    "flatten_two_ranks": ('fn bad()->void {var a:[[i32;2];2]=[[1,2],[3,4]];let p:*i32=a;}', r"element|expected|type"),
    "flatten_cast": ('fn bad()->void {var a:[[i32;2];2]=[[1,2],[3,4]];let p=a as *i32;}', r"element|expected|type"),
    "literal_cast_escape": ('fn bad()->*i32 {return [1,2,3] as *i32;}', r"escape|outlive|lifetime|local|storage|owner"),
}


def verify(compiler, clang, root):
    env = dict(os.environ, VYX_CLANG=str(clang))
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(root)
    records = []

    def run(*command, expected=0):
        result = subprocess.run(list(map(str,command)),cwd=root,env=env,text=True,
                                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
        assert result.returncode == expected, (command,result.returncode,result.stdout)
        return result.stdout

    source = root / "ffi.vyx"; source.write_text(VYX_SOURCE,encoding="utf-8")
    csource = root / "provider.c"; csource.write_text(C_SOURCE,encoding="utf-8")
    hostobj = root / ("provider.obj" if os.name=="nt" else "provider.o")
    run(clang, "-O2", "-c", csource, "-o", hostobj)
    for level in ("-O0", "-O2"):
        exe = root / ("host-" + level[1:] + (".exe" if os.name=="nt" else ""))
        run(compiler, source, level, "--jobs", "1", "--emit=exe", "--link-obj", hostobj, "-o", exe)
        run(exe, expected=42)
        records.append({"level":level,"host_execution_exit":42,"size":exe.stat().st_size,"sha256":hashlib.sha256(exe.read_bytes()).hexdigest()})

    for name, (text, expected) in NEGATIVE.items():
        bad = root / (name+".vyx");bad.write_text(text+"\n",encoding="utf-8")
        diagnostic = run(compiler, bad, "--jobs", "1", "--emit=mir", expected=1)
        assert "error[" in diagnostic and re.search(expected,diagnostic,re.I), (name,diagnostic)
        assert "invalid buffer handle" not in diagnostic and "cannot modify literal bytes" not in diagnostic, diagnostic

    # Compile the same real translation units for foreign ABIs without
    # platform startup files or execution. Both Vyx and C objects must match.
    cross = [("x86_64-unknown-linux-gnu",62),("aarch64-unknown-linux-gnu",183)]
    targets = run(clang,"--print-targets")
    has_wasm = bool(re.search(r"(?m)^\s*wasm32\s+-",targets))
    if has_wasm:
        cross.append(("wasm32-unknown-unknown",None))
    else:
        print("Wasm object validation skipped: selected clang has no wasm32 backend")
    (root/"Vyx.toml").write_text('[project]\nname="array_ffi_cross"\ndefault="probe"\n[targets.probe]\nkind="object"\nsources=["ffi.vyx"]\n',encoding="utf-8")
    for triple, machine in cross:
        receipt = root/(triple+".receipt");cobj=root/(triple+"-c.o")
        run(compiler,"build","--target","probe","--triplet",triple,"--jobs","1","-O2","--artifact-file",receipt)
        vxobj=Path(receipt.read_text(encoding="utf-8").strip())
        assert vxobj.is_absolute() and vxobj.is_file(), (triple,vxobj)
        run(clang,"--target="+triple,"-ffreestanding","-O2","-c",csource,"-o",cobj)
        for obj in (vxobj,cobj):
            relative=artifact_relative_path(obj,root)
            data=obj.read_bytes()
            if machine is None:
                assert data.startswith(b"\x00asm\x01\x00\x00\x00") and b"linking" in data,(triple,obj,data[:24])
            else:
                assert data[:6]==b"\x7fELF\x02\x01" and struct.unpack_from("<HH",data,16)==(1,machine),(triple,obj,data[:24])
            records.append({"triple":triple,"object":str(relative),"size":len(data),"sha256":hashlib.sha256(data).hexdigest(),"first24":data[:24].hex(),"machine":machine})
    (root/"acceptance.json").write_text(json.dumps({"records":records,"safety_rejections":list(NEGATIVE)},indent=2),encoding="utf-8")
    print(f"Array pointer FFI: 2 host executions, {len(NEGATIVE)} source safety rejections, {len(cross)*2} real cross-ABI objects PASS")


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
        with tempfile.TemporaryDirectory(prefix="vyx-array-ffi-") as tmp:
            verify(args.compiler.resolve(),args.clang.resolve(),Path(tmp))
