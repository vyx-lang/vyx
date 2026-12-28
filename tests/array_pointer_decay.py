"""Array-to-typed-pointer decay: real aliasing, write permissions and storage escape."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


POSITIVE = {
    "literal_storage": """
fn main()->i32 {
    let p:*i32=[18,20,2];
    p[0]=19;
    ptr_write(ptr_offset(p,2usize),3);
    return p[0]+p[1]+p[2];
}
""",
    "mutable_existing_alias": """
fn main()->i32 {
    var arr:[i32;2]=[20,20];
    let p:*i32=arr;
    p[1]=22;
    return arr[0]+arr[1];
}
""",
    "shared_existing_read": """
fn main()->i32 {
    let arr:[i32;3]=[17,19,6];
    let p:*i32=arr;
    return p[0]+ptr_read(ptr_offset(p,1usize))+p[2];
}
""",
    "independent_literals": """
fn main()->i32 {
    let a:*i32=[20,1];
    let b:*i32=[20,2];
    a[0]=21;
    return a[0]+b[0]+a[1];
}
""",
    "exact_element": """
fn main()->i32 {
    let p:*u64=[40u64,1u64];
    p[1]=2u64;
    return (p[0]+p[1]) as i32;
}
""",
    "readonly_parameter_chain": """
fn leaf(p:*i32)->i32 { return p[0]+p[1]; }
fn read_recursive(p:*i32,n:i32)->i32 { if(n==0){return leaf(p);} return read_recursive(p,n-1); }
fn main()->i32 { let a=[20,22]; let p:*i32=a; return read_recursive(p,3); }
""",
    "mutable_parameter_alias": """
fn write(p:*i32)->void { ptr_write(ptr_offset(p,1usize),22); }
fn forward(p:*i32)->void { write(p); }
fn main()->i32 { var a=[20,20]; let p:*i32=a; forward(p); return a[0]+a[1]; }
""",
    "group_literal": """
fn main()->i32 {
    let p:*i32=([20,21]);
    p[1]=22;
    return p[0]+p[1];
}
""",
    "nested_group_named_cast_alias": """
fn main()->i32 {
    var a=[20,20];
    let p=(((a))) as *i32;
    p[1]=22;
    return a[0]+a[1];
}
""",
    "group_literal_explicit_cast": """
fn main()->i32 {
    let p=(([20,21])) as *i32;
    p[1]=22;
    return ptr_read(p)+p[1];
}
""",
    "conditional_literal_storage": """
fn sum(flag:bool)->i32 {
    let p:*i32=if(flag){[20,20]}else{[20,21]};
    p[1]=22;
    return p[0]+p[1];
}
fn main()->i32 { return sum(true)+sum(false)-42; }
""",
    "conditional_named_alias": """
fn sum(flag:bool)->i32 {
    var a=[20,20];var b=[20,20];
    let p:*i32=if(flag){a}else{b};
    p[1]=22;
    if(flag){return a[0]+a[1]+b[1]-20;}
    return b[0]+b[1]+a[1]-20;
}
fn main()->i32 { return sum(true)+sum(false)-42; }
""",
    "match_literal_storage": """
fn sum(flag:bool)->i32 {
    let p:*i32=match flag {case true=>[20,20],case false=>[20,21]};
    p[1]=22;
    return p[0]+p[1];
}
fn main()->i32 { return sum(true)+sum(false)-42; }
""",
}


# Diagnostics must be source-language failures, never a compiler panic or
# a linker failure. The alternatives allow ownership diagnostics to use the
# centrally shared exact wording rather than prescribing a duplicate string.
NEGATIVE = {
    "shared_write": ("fn bad()->void { let a=[1,2]; let p:*i32=a; *p=3; }", r"shared|immutable|write"),
    "shared_offset_write": ("fn bad()->void { let a=[1,2]; let p:*i32=a; ptr_write(ptr_offset(p,1usize),3); }", r"shared|immutable|write"),
    "mismatched_named": ("fn bad()->void { let a:[i64;2]=[1,2]; let p:*i32=a; }", r"element|expected|type"),
    "mismatched_literal": ("fn bad()->void { let p:*i32=[1i64,2i64]; }", r"element|expected|type"),
    "empty_literal": ("fn bad()->void { let p:*i32=[]; }", r"empty|non.empty|zero"),
    "empty_named": ("fn bad()->void { let a:[i32;0]=[]; let p:*i32=a; }", r"empty|non.empty|zero"),
    "named_return_escape": ("fn bad()->*i32 { var a=[1,2]; let p:*i32=a; return p; }", r"escape|outlive|lifetime|local|owner|storage"),
    "literal_return_escape": ("fn bad()->*i32 { let p:*i32=[1,2]; return p; }", r"escape|outlive|lifetime|local|owner|storage"),
    "direct_literal_return_escape": ("fn bad()->*i32 { return [1,2]; }", r"escape|outlive|lifetime|local|owner|storage|array|expected"),
    "outer_assignment_escape": ("fn bad()->void { var p:*i32=null; { var a=[1,2]; p=a; } let x=ptr_read(p); }", r"escape|outlive|lifetime|local|owner|storage"),
    "offset_return_escape": ("fn bad()->*i32 { let p:*i32=[1,2]; return ptr_offset(p,1usize); }", r"escape|outlive|lifetime|local|owner|storage"),
    "aggregate_return_escape": ("struct Holder { p:*i32 } fn bad()->Holder { let p:*i32=[1,2]; return Holder {p:p}; }", r"escape|outlive|lifetime|local|owner|storage"),
    "closure_return_escape": ("fn bad()->fn()->i32 { let p:*i32=[1,2]; return [p]() -> i32 { return *p; }; }", r"escape|outlive|lifetime|local|owner|storage|capture"),
    "shared_write_parameter": ("fn set(p:*i32)->void { *p=3; } fn bad()->void { let a=[1,2]; let p:*i32=a; set(p); }", r"shared|write"),
    "shared_transitive_write": ("fn a(p:*i32)->void { b(p); } fn b(p:*i32)->void { *p=4; } fn bad()->void { let arr=[1,2]; let p:*i32=arr; a(p); }", r"shared|write"),
    "shared_recursive_write": ("fn edit(p:*i32,n:i32)->void { if(n==0){*p=1;return;} edit(p,n-1); } fn bad()->void { let arr=[1,2]; let p:*i32=arr; edit(p,3); }", r"shared|write"),
    "parameter_escape": ("fn leak(p:*i32)->*i32 { return p; } fn bad()->void { let p:*i32=[1,2]; let escaped=leak(p); }", r"escape|outlive|lifetime"),
    "transitive_parameter_escape": ("fn leak(p:*i32)->*i32 { return p; } fn forward(p:*i32)->*i32 { return leak(p); } fn bad()->void { let p:*i32=[1,2]; let escaped=forward(p); }", r"escape|outlive|lifetime"),
    "shared_native_parameter": ('extern "C" { fn external_write(p:*i32)->void; } fn bad()->void { let a=[1,2]; let p:*i32=a; external_write(p); }', r"shared|opaque|native|escape"),
    "aggregate_argument_escape": ("fn opaque(v:(*i32,i32))->void {} fn bad()->void { let p:*i32=[1,2]; opaque((p,0)); }", r"aggregate|unmodeled|escape"),
    "symbolic_aggregate_argument_escape": ("fn opaque(v:(*i32,i32))->void {} fn forward(p:*i32)->void { opaque((p,0)); } fn bad()->void { let p:*i32=[1,2]; forward(p); }", r"escape|outlive|lifetime"),
    "heap_storage_escape": ("fn bad()->void { let p:*i32=[1,2]; let holder=new(p); }", r"escape|outlive|storage"),
    "symbolic_heap_storage_escape": ("fn save(p:*i32)->void { let holder=new(p); } fn bad()->void { let p:*i32=[1,2]; save(p); }", r"escape|outlive|storage"),
    "heap_delete_decay": ("fn bad()->void { let p:*i32=[1,2]; delete(p); }", r"delete.*array|array.*storage"),
    "symbolic_heap_delete_decay": ("fn destroy(p:*i32)->void { delete(p); } fn bad()->void { let p:*i32=[1,2]; destroy(p); }", r"escape|outlive|storage"),
    "local_static_initializer_escape": ("fn bad()->void { let p:*i32=[1,2]; static let saved:*i32=p; }", r"escape|outlive|storage|static"),
    "symbolic_local_static_escape": ("fn save(p:*i32)->void { static let saved:*i32=p; } fn bad()->void { let p:*i32=[1,2]; save(p); }", r"escape|outlive|storage"),
    "shared_atomic_write": ("fn bad()->void { let a=[1,2]; let p:*i32=a; ptr_atomic_store(p,3); }", r"shared|write"),
    "shared_atomic_write_parameter": ("fn update(p:*i32)->void { ptr_atomic_fetch_add(p,1); } fn bad()->void { let a=[1,2]; let p:*i32=a; update(p); }", r"shared|write"),
    "atomic_pointer_store_escape": ("fn bad(dst:**i32)->void { let p:*i32=[1,2]; ptr_atomic_store(dst,p); }", r"escape|outlive|storage"),
    "ffi_return_alias_escape": ('extern "C" { fn alias(p:*i32)->*i32; } fn bad()->*i32 { let p:*i32=[1,2]; return alias(p); }', r"escape|outlive|storage"),
    "enum_match_escape": ("enum Holder { Empty, Value(*i32) } fn bad()->*i32 { let p:*i32=[1,2]; let value=Holder::Value(p); return match value { case Value(q)=>q, case Empty=>null }; }", r"escape|outlive|storage"),
    "constant_index_oob": ("fn bad()->i32 { let p:*i32=[1,2]; return p[2]; }", r"out of bounds"),
    "constant_offset_oob": ("fn bad()->i32 { let p:*i32=[1,2]; return ptr_read(ptr_offset(p,2usize)); }", r"out of bounds"),
    "moved_owner_parameter": ('fn inspect(p:*String)->void {} fn bad()->void { var a:[String;1]=[String::from("owner")]; let p:*String=a; let moved=a; inspect(p); }', r"moved|owner|pointer"),
    "live_owner_borrow_parameter": ("fn inspect(p:*i32)->void {} fn bad()->i32 { var a=[1,2]; let p:*i32=a; let b=&a; inspect(p); return b[0]; }", r"borrow|exclusive|write"),
    "group_direct_return_escape": ("fn bad()->*i32 { return (([1,2])); }", r"escape|outlive|lifetime|local|owner|storage|array"),
    "conditional_literal_return_escape": ("fn bad(flag:bool)->*i32 { return if(flag){[1,2]}else{[3,4]}; }", r"escape|outlive|lifetime|local|owner|storage|array"),
    "conditional_named_return_escape": ("fn bad(flag:bool)->*i32 { var a=[1,2]; var b=[3,4]; let p:*i32=if(flag){a}else{b}; return p; }", r"escape|outlive|lifetime|local|owner|storage"),
    "owned_array_raw_read": ('fn bad()->void { var a:[String;1]=[String::from("owner")]; let p:*String=a; let value=ptr_read(p); }', r"raw move|owned array element|array.derived pointer"),
    "owned_array_raw_write": ('fn bad()->void { var a:[String;1]=[String::from("owner")]; let p:*String=a; ptr_write(p,String::from("replacement")); }', r"raw move|overwrite|owned array element"),
    "owned_array_transitive_raw_read": ('fn take(p:*String)->String { return ptr_read(p); } fn forward(p:*String)->String { return take(p); } fn bad()->void { var a:[String;1]=[String::from("owner")]; let p:*String=a; let value=forward(p); }', r"escape|outlive|owned array element"),
    "owned_array_transitive_raw_write": ('fn replace(p:*String)->void { ptr_write(p,String::from("replacement")); } fn forward(p:*String)->void { replace(p); } fn bad()->void { var a:[String;1]=[String::from("owner")]; let p:*String=a; forward(p); }', r"escape|outlive|owned array element"),
}

DEVICE_NEGATIVE = ("fn bad()->void { let p:*f32=[1.0f32,2.0f32]; gpu_cp_async_4(p,p,4u32); }", r"escape|array pointer")


def verify(compiler, root):
    env = dict(os.environ, VYX_STDLIB=str(Path(__file__).resolve().parents[1] / "stdlib"))

    def run(command, config=env):
        return subprocess.run(list(map(str, command)), cwd=root, env=config, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)

    for name, text in POSITIVE.items():
        source = root / (name + ".vyx")
        source.write_text(text, encoding="utf-8")
        # Optimization must preserve aliasing, not turn the array into a
        # detached SSA copy or synthesize a pointer to an invalid address.
        for level in ("-O0", "-O2"):
            exe = root / (name + level[1:] + (".exe" if os.name == "nt" else ""))
            built = run([compiler, source, "--jobs", "1", level, "--emit=exe", "-o", exe])
            assert built.returncode == 0, (name, level, built.stdout)
            result = run([exe])
            assert result.returncode == 42, (name, level, result.returncode, result.stdout)

    def reject(name,text,expected,config=env):
        source = root / (name + ".vyx")
        source.write_text(text + "\n", encoding="utf-8")
        failed = run([compiler, source, "--jobs", "1", "--emit=mir"],config)
        assert failed.returncode == 1, (name, failed.returncode, failed.stdout)
        assert "error[" in failed.stdout and re.search(expected, failed.stdout, re.I), (name, failed.stdout)
        assert "invalid buffer handle" not in failed.stdout and "cannot modify literal bytes" not in failed.stdout, (name, failed.stdout)
    for name,(text,expected) in NEGATIVE.items(): reject(name,text,expected)
    # This is a frontend-only device check, not a GPU runtime execution.
    device=dict(env,VYX_TARGET_TRIPLE="nvptx64-nvidia-cuda",VYX_TARGET_LAYOUT="64,8,1,2,4,8,4,8,0",
        VYX_TARGET_FLAGS=json.dumps(["--target=nvptx64-nvidia-cuda","-march=sm_80","--cuda-feature=+ptx70"]))
    reject("opaque_device_argument",*DEVICE_NEGATIVE,config=device)
    print(f"array pointer decay: {len(POSITIVE)*2} actual executions, {len(NEGATIVE)+1} source safety rejections PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    if args.work:
        root = args.work.resolve(); root.mkdir(parents=True, exist_ok=False)
        verify(args.compiler.resolve(), root)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx-array-decay-") as directory:
            verify(args.compiler.resolve(), Path(directory))
