"""Typed heap count/size, fixed-array initialization and allocation safety.

No large allocations are requested by this test. Overflow cases use an
allocator that exits with a sentinel if actually called, so a mere allocation
failure cannot masquerade as pre-allocation checked arithmetic.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile

POSITIVE = {
    "scalar_and_count": r"""
fn make(n:usize)->*i32 {return new::<i32>(7,count:n);}
fn next_seed(calls:*i32)->i32 {*calls+=1;return 17;}
fn main()->i32 {
    let scalar=new::<i32>(9);
    if(*scalar!=9){return 1;} delete(scalar);
    let defaulted=new::<i32>();
    if(*defaulted!=0){return 2;} delete(defaulted);
    let from_count=new::<i32>(count:9);
    var i=0usize;
    while(i<9){if(from_count[i]!=0){return 3;} i+=1;}
    from_count[8]=42;
    if(ptr_read(ptr_offset(from_count,8usize))!=42){return 4;} delete(from_count);
    let repeated=make(7usize);
    i=0; while(i<7){if(repeated[i]!=7){return 5;} i+=1;}
    repeated[6]=99; if(repeated[0]!=7 || repeated[6]!=99){return 6;} delete(repeated);
    let calls=new(0);
    let once=new::<i32>(next_seed(calls),count:4);
    if(*calls!=1 || once[0]!=17 || once[3]!=17){return 10;}
    delete(once);delete(calls);
    let sized=new::<u64>(11u64,size:3usize);
    if(sized[0]!=11u64 || sized[1]!=11u64 || sized[2]!=11u64){return 7;} delete(sized);
    let empty=new::<i32>(count:0);
    if(empty!=null){return 8;} delete(empty);
    let flag=new::<bool>();if(*flag){return 9;}delete(flag);
    return 42;
}
""",
    "fixed_arrays": r"""
fn main()->i32 {
    let zeros:[i32,9]={0};
    let empty_list:[i32;3]={};
    let partial:[i32,4]={1,2};
    let canonical:[i32;4]=partial;
    let full:[i32;3]=[4,5,6];
    let nested:[[i32,2],2]={{1},{2,3}};
    let no_elements:[i32;0]={};
    let empty_inferred_type:[i32,0]={};
    if(zeros[8]!=0 || empty_list[2]!=0 || partial[0]!=1 || partial[1]!=2 || partial[2]!=0 || partial[3]!=0){return 1;}
    if(canonical[1]!=2 || full[2]!=6 || nested[0][0]!=1 || nested[0][1]!=0 || nested[1][0]!=2 || nested[1][1]!=3){return 2;}
    let zero_filled=new::<[i32,9]>(0);
    if(zero_filled[0][0]!=0 || zero_filled[0][8]!=0){return 11;}delete(zero_filled);
    let filled=new::<[i32,9]>(7);
    var i=0usize; while(i<9){if(filled[0][i]!=7){return 3;}i+=1;}
    filled[0][8]=42;if(filled[0][0]!=7 || filled[0][8]!=42){return 4;}delete(filled);
    let fixed=new::<[i32;3]>([4,5,6]);
    if(fixed[0][0]!=4 || fixed[0][2]!=6){return 5;}delete(fixed);
    let braces=new::<[i32,3]>({1,2});
    if(braces[0][0]!=1 || braces[0][1]!=2 || braces[0][2]!=0){return 6;}delete(braces);
    let defaulted=new::<[i32;3]>();
    if(defaulted[0][0]!=0 || defaulted[0][2]!=0){return 7;}delete(defaulted);
    // One large nonzero fixed-array fill exceeds the usual Windows stack.
    // It must write the actual heap array directly, not copy a hidden temporary.
    let big=new::<[u8;2000000]>(7u8);
    if(big[0][0]!=7u8 || big[0][1000000]!=7u8 || big[0][1999999]!=7u8){return 20;}
    big[0][1999999]=42u8;if(big[0][0]!=7u8 || big[0][1999999]!=42u8){return 21;}delete(big);
    let zero_length=new::<[i32;0]>();
    if(zero_length==null){return 8;}delete(zero_length);
    // Count is measured in complete T objects, not individual scalar cells.
    let large_fill=new::<[i32;64]>(7);
    i=0;while(i<64){if(large_fill[0][i]!=7){return 12;}i+=1;}
    large_fill[0][63]=42;
    if(large_fill[0][0]!=7 || large_fill[0][63]!=42){return 13;}delete(large_fill);
    let rows=new::<[i32;2]>(count:3);
    if(rows[0][1]!=0 || rows[1][0]!=0 || rows[2][1]!=0){return 9;}
    rows[2][1]=42;
    if(rows[0][1]!=0 || rows[2][1]!=42){return 10;}delete(rows);
    return 42;
}
""",
    "all_user_initializers": r"""
const N:i32=5;
const constant_repeat=[7;N];
const constant_partial:[i32;4]=[1,2];
const constant_nested:[[i32;2];2]=[[1],[2,3]];
fn seed(calls:*i32)->i32 {*calls+=1;return 17;}
fn generic_array<T>()->*[T;5] where T: Integer {return new::<[T;5]>(0);}
fn generic_count<T>(n:u128)->*T where T: Integer {return new::<T>(count:n);}
fn main()->i32 {
    let braces:[i32;5]={0};
    let zero=[0;5];
    let square:[i32;5]=[0];
    let partial:[i32;5]=[1,2];
    let empty:[i32;5]=[];
    let nested:[[i32;2];2]=[[1],[2,3]];
    let three:[[i32;2];3]={1,2,3,4,5};
    var i=0usize;while(i<5){if(braces[i]!=0 || zero[i]!=0 || square[i]!=0 || empty[i]!=0 || constant_repeat[i]!=7){return 1;}i+=1;}
    if(partial[0]!=1 || partial[1]!=2 || partial[2]!=0 || partial[4]!=0 || constant_partial[2]!=0){return 2;}
    if(nested[0][0]!=1 || nested[0][1]!=0 || nested[1][1]!=3 || constant_nested[0][1]!=0 || constant_nested[1][1]!=3){return 3;}
    if(three[0][1]!=2 || three[1][0]!=3 || three[1][1]!=4 || three[2][0]!=5 || three[2][1]!=0){return 4;}
    let calls=new::<i32>();
    let repeated=[seed(calls);4];
    if(*calls!=1 || repeated[0]!=17 || repeated[3]!=17){return 5;}
    let zero_repeated=[seed(calls);0];
    if(*calls!=2){return 6;}
    let no_values=new::<i32>(seed(calls),count:0);if(no_values!=null || *calls!=3){return 13;}delete(no_values);delete(calls);
    let heap=new::<[i32;5]>(0);
    if(heap[0][0]!=0 || heap[0][4]!=0){return 7;}delete(heap);
    let scalar=new::<i32>();if(*scalar!=0){return 8;}delete(scalar);
    let counted=new::<i32>(count:5u128);counted[4]=42;
    if(counted[0]!=0 || counted[4]!=42){return 9;}delete(counted);
    let g=generic_array::<u128>();
    if(g[0][4]!=0u128){return 11;}delete(g);
    let gc=generic_count::<u32>(3u128);gc[2]=42;
    if(gc[0]!=0u32 || gc[2]!=42u32){return 12;}delete(gc);
    let sized=new::<i32>(7,size:5i128);
    if(sized[0]!=7 || sized[4]!=7){return 10;}delete(sized);
    return 42;
}
""",
    "repeat_zero_owner_cleanup": r"""
struct Owned { counter:*i32 }
impl Owned { fn drop(&mut self)->void { *self.counter+=1; } }
fn main()->i32 {
    let count=new::<i32>();
    let empty=[Owned{counter:count};0];
    if(*count!=1){return 1;}
    let no_default_needed=new::<Owned>(count:0);if(no_default_needed!=null || *count!=1){return 2;}delete(no_default_needed);
    let no_owner=new::<Owned>(Owned{counter:count},count:0);
    if(no_owner!=null || *count!=2){return 3;}delete(no_owner);
    delete(count);return 42;
}
""",
    "counted_frequency": r"""
static var constructed:i32=0;
static var dropped:i32=0;
struct Tracked { id:i32 }
impl Tracked {
    pub fn new()->Self {constructed+=1;return Self{id:constructed};}
    fn drop(&mut self)->void {dropped=dropped*10+self.id;}
}
struct FrequencyArray<T> where T:Integer {data:*T,size:u128,freqed:bool}
impl<T> FrequencyArray<T> where T:Integer {
    pub fn new(data:*T,size:u128)->Self {return Self{data:data,size:size,freqed:false};}
    pub fn toFreq(&mut self)->void {let B=self.size+1;for i in 0..self.size {let s=self.data[i]%B;self.data[s]+=B;}self.freqed=true;}
    pub fn deFreq(&mut self)->void {if(!self.freqed){return;}let B=self.size+1;for i in 0..self.size {self.data[i]=self.data[i]%B;}self.freqed=false;}
    pub fn getFreq(&self,index:u128)->u128 {if(!self.freqed){return 0;}return self.data[index]/(self.size+1);}
}
fn seed(calls:*i32)->i32 {*calls+=1;return 7;}
fn main()->i32 {
    let startup=new::<Tracked>(count:3);
    if(constructed!=3 || startup[0].id!=1 || startup[2].id!=3){return 1;}delete(startup);if(dropped!=321){return 2;}
    let local:*i32=[0;5];local[4]=42;if(local[0]!=0 || local[4]!=42){return 3;}
    let calls=new::<i32>();let h=new::<[i32;5]>(seed(calls));
    if(*calls!=1 || h[0][0]!=7 || h[0][4]!=7){return 4;}delete(h);delete(calls);
    let h2=new::<[i32;5]>([1,2]);if(h2[0][0]!=1 || h2[0][4]!=0){return 5;}delete(h2);
    let p=new::<i32>(count:5);
    p[0]=1;p[1]=2;p[2]=1;p[3]=3;p[4]=4;
    var f=FrequencyArray::<i32>::new(p,5);f.toFreq();if(f.getFreq(1)!=2){return 6;}f.deFreq();if(p[2]!=1){return 7;}delete(p);
    return 42;
}
""",
    "custom_allocator": r"""
extern "C" { fn calloc(count:usize,size:usize)->rawptr; fn free(address:rawptr)->void; }
fn main()->i32 {
    let trace=new::<[usize;6]>(0usize);
    let allocate=[trace](bytes:usize,alignment:usize)->rawptr {
        trace[0][0]+=1; trace[0][1]=bytes; trace[0][2]=alignment;
        return calloc(1,bytes);
    };
    let release=[trace](address:rawptr,bytes:usize,alignment:usize)->void {
        trace[0][3]+=1; trace[0][4]=bytes; trace[0][5]=alignment;
        free(address);
    };
    let n=13usize;
    let p=new::<i32>(7,count:n,allocate,release);
    if(trace[0][0]!=1 || trace[0][1]<n*sizeof::<i32>() || trace[0][2]<alignof::<i32>() || trace[0][3]!=0){return 1;}
    if(p[0]!=7 || p[12]!=7){return 2;}p[12]=42;
    delete(p);
    if(trace[0][3]!=1 || trace[0][4]!=trace[0][1] || trace[0][5]!=trace[0][2]){return 3;}
    let no_alloc=[trace](bytes:usize,alignment:usize)->rawptr {trace[0][0]+=1;return calloc(1,bytes);};
    let no_release=[trace](address:rawptr,bytes:usize,alignment:usize)->void {trace[0][3]+=1;free(address);};
    let empty=new::<i32>(7,count:0,no_alloc,no_release);
    if(empty!=null){return 4;}delete(empty);
    if(trace[0][0]!=1 || trace[0][3]!=1){return 5;}
    delete(trace);return 42;
}
""",
    "brace_constants_and_elision": r"""
const fixed:[i32,4]={1,2};
const flat:[[i32,2],2]={1,2,3};
const no_values:[i32;0]={};
fn main()->i32 {
    let runtime:[[i32;2];2]={1,2,3};
    let inferred={19,23};
    let typed:[i32;2]=inferred;
    if(fixed[0]!=1 || fixed[1]!=2 || fixed[2]!=0 || fixed[3]!=0){return 1;}
    if(flat[0][0]!=1 || flat[0][1]!=2 || flat[1][0]!=3 || flat[1][1]!=0){return 2;}
    if(runtime[0][0]!=1 || runtime[0][1]!=2 || runtime[1][0]!=3 || runtime[1][1]!=0){return 3;}
    return typed[0]+typed[1];
}
""",
    "independent_owner_defaults": r"""
static var constructed:i32=0;
static var dropped:i32=0;
struct Defaulted { id:i32 }
impl Defaulted {
    pub fn new()->Self {constructed+=1;return Self{id:constructed};}
    fn drop(&mut self)->void {dropped=dropped*10+self.id;}
}
fn main()->i32 {
    let one=new::<String>();
    if(str_len(one[0].as_str())!=0){return 1;}
    one[0].push_str("single");
    if(str_len(one[0].as_str())!=6){return 2;}
    delete(one);
    let words=new::<String>(count:3);
    if(str_len(words[0].as_str())!=0 || str_len(words[1].as_str())!=0 || str_len(words[2].as_str())!=0){return 3;}
    words[0].push_str("a");words[1].push_str("bb");words[2].push_str("ccc");
    if(str_len(words[0].as_str())!=1 || str_len(words[1].as_str())!=2 || str_len(words[2].as_str())!=3){return 4;}
    delete(words);
    let fixed_words=new::<[String;2]>();
    fixed_words[0][0].push_str("left");fixed_words[0][1].push_str("right");
    if(str_len(fixed_words[0][0].as_str())!=4 || str_len(fixed_words[0][1].as_str())!=5){return 9;}
    delete(fixed_words);
    let item=new::<Defaulted>();
    if(constructed!=1 || item[0].id!=1 || dropped!=0){return 5;}
    delete(item);if(dropped!=1){return 6;}
    constructed=0;dropped=0;
    let items=new::<Defaulted>(count:3);
    if(constructed!=3 || items[0].id!=1 || items[1].id!=2 || items[2].id!=3 || dropped!=0){return 7;}
    delete(items);if(dropped!=321){return 8;}
    return 42;
}
""",
    "complete_noncopy_elements": r"""
struct Owned { counter:*i32, value:i32 }
impl Owned { fn drop(&mut self)->void { *self.counter+=self.value; } }
fn main()->i32 {
    let counter=new(0);
    let p=new::<[Owned,2]>({Owned{counter:counter,value:19},Owned{counter:counter,value:23}});
    if(*counter!=0){return 1;}delete(p);
    let total=*counter;delete(counter);return total;
}
""",
}

NEGATIVE = {
    "negative_count": ('fn bad()->void {let p=new::<i32>(count:-1);delete(p);}', r"count|size|negative|range|overflow"),
    "static_indirect_heap": ('static var p:*i32=new::<i32>(count:3); fn main()->i32 {return 0;}', r"indirect call may conflict with static storage"),
    "constant_overflow": ('fn bad()->void {let p=new::<i64>(count:18446744073709551615u64);delete(p);}', r"count|size|range|overflow"),
    "duplicate_count": ('fn bad()->void {let p=new::<i32>(count:2,size:3);delete(p);}', r"count|size|duplicate|argument|expected"),
    "excess_braces": ('fn bad()->void {let a:[i32,2]={1,2,3};}', r"array|initializer|length|too many|element"),
    "excess_square": ('fn bad()->void {let a:[i32;2]=[1,2,3];}', r"array|length|expected|too many|element"),
    "negative_repeat": ('fn bad()->void {let a=[0;-1];}', r"repeat|array|length|negative|range"),
    "dynamic_repeat": ('fn bad(n:usize)->void {let a=[0;n];}', r"constant|repeat|array|length"),
    "noncopy_repeat_array": ('fn bad()->void {let a=[String::from("x");2];}', r"copy|repeat|initializer|own|move"),
    "square_unsafe_partial": ('struct Need { n:i32 } impl Need {fn drop(&mut self)->void{}} fn bad()->void {let a:[Need;2]=[Need{n:1}];}', r"safe default|initializer|constructor|explicit value"),
    "wide_count_overflow": ('fn bad()->void {let p=new::<u8>(count:340282366920938463463374607431768211455u128);delete(p);}', r"count|size|range|overflow|conversion"),
    "nested_shape": ('fn bad()->void {let a:[[i32;2];2]={{1,2,3},{4}};}', r"array|initializer|length|too many|element"),
    "unsafe_default": ('struct Need { n:i32 } impl Need {fn drop(&mut self)->void{}} fn bad()->void {let p=new::<Need>();delete(p);}', r"safe default|initializer|constructor|explicit value"),
    "unsafe_partial_default": ('struct Need { n:i32 } impl Need {fn drop(&mut self)->void{}} fn bad()->void {let a:[Need;2]={Need{n:1}};}', r"safe default|initializer|constructor|explicit value"),
    "overlarge_flat_dimensions": ('fn bad()->void {let a:[[i32;2];2]={1,2,3,4,5};}', r"array|initializer|length|too many|element"),
    "irregular_row_literal": ('fn bad()->void {let a:[[i32;2];2]={{1,2},[3,4,5]};}', r"array|initializer|length|expected|type|element"),
    "owner_zero_fill_scalar": ('fn bad()->void {let p=new::<[String;2]>(0);delete(p);}', r"zero|default|initializer|type|owner"),
    "owner_zero_fill_brace": ('fn bad()->void {let p=new::<[String;2]>({0});delete(p);}', r"zero|default|initializer|type|owner"),
    "noncopy_repeat_count": ('struct Owned { n:i32 } impl Owned {fn drop(&mut self)->void{}} fn bad()->void {let p=new::<Owned>(Owned{n:1},count:2);delete(p);}', r"copy|repeat|initializer|own|move"),
    "noncopy_repeat_fixed": ('struct Owned { n:i32 } impl Owned {fn drop(&mut self)->void{}} fn bad()->void {let p=new::<[Owned;2]>(Owned{n:1});delete(p);}', r"copy|repeat|initializer|own|move"),
}

# Both runtime rejects are checked before any allocator invocation. The
# function argument deliberately prevents the front end treating the count
# as a constant. No enormous allocation request is actually made.
TRAP_PREFIX = r"""
extern "C" {fn exit(code:i32)->void;}
fn poison_allocate(bytes:usize,alignment:usize)->rawptr {exit(99);return null;}
fn poison_release(address:rawptr,bytes:usize,alignment:usize)->void {exit(98);}
"""
TRAPS = {
    "dynamic_negative": TRAP_PREFIX + r"""
fn allocate(n:i64)->*i32{return new::<i32>(0,count:n,poison_allocate,poison_release);}
fn main()->i32 {let p=allocate(-1i64);delete(p);return 42;}
""",
    "dynamic_wide_negative": TRAP_PREFIX + r"""
fn allocate(n:i128)->*i32{return new::<i32>(count:n,poison_allocate,poison_release);}
fn main()->i32 {let p=allocate(-1i128);delete(p);return 42;}
""",
    "dynamic_wide_overflow": TRAP_PREFIX + r"""
fn allocate(n:u128)->*u8{return new::<u8>(count:n,poison_allocate,poison_release);}
fn main()->i32 {let p=allocate(340282366920938463463374607431768211455u128);delete(p);return 42;}
""",
    "allocator_failure": TRAP_PREFIX + r"""
fn fail_allocate(bytes:usize,alignment:usize)->rawptr{return null;}
fn main()->i32 {let p=new::<i32>(count:3,fail_allocate,poison_release);delete(p);return 42;}
""",
    "dynamic_overflow": TRAP_PREFIX + r"""
fn allocate(n:usize)->*i64{return new::<i64>(0,count:n,poison_allocate,poison_release);}
fn main()->i32 {let p=allocate(0usize-1usize);delete(p);return 42;}
""",
}


def verify(compiler, root, selected=None):
    env=dict(os.environ,VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1")
    env["TEMP"]=env["TMP"]=env["TMPDIR"]=str(root)
    receipt={"runs":[],"rejections":[],"runtime_traps":[]}

    def run(*command):
        return subprocess.run(list(map(str,command)),cwd=root,env=env,text=True,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=90)

    def compile_case(name, source, level):
        src=root/(name+".vyx");src.write_text(source,encoding="utf-8")
        exe=root/(name+"-"+level[1:]+(".exe" if os.name=="nt" else ""))
        built=run(compiler,src,"--jobs","1",level,"--emit=exe","-o",exe)
        assert built.returncode==0 and exe.is_file(),(name,level,built.returncode,built.stdout)
        return exe

    for name,source in POSITIVE.items():
        if selected and name not in selected: continue
        for level in ("-O0","-O2"):
            exe=compile_case(name,source,level);result=run(exe)
            assert result.returncode==42,(name,level,result.returncode,result.stdout)
            receipt["runs"].append({"case":name,"level":level,"exit":result.returncode,
                                     "sha256":hashlib.sha256(exe.read_bytes()).hexdigest()})
    for name,(source,expected) in NEGATIVE.items():
        if selected and name not in selected: continue
        src=root/(name+".vyx");src.write_text(source+"\n",encoding="utf-8")
        failed=run(compiler,src,"--jobs","1","--emit=mir")
        assert failed.returncode==1 and "error[" in failed.stdout and re.search(expected,failed.stdout,re.I),(name,failed.returncode,failed.stdout)
        assert "invalid buffer handle" not in failed.stdout and "cannot modify literal bytes" not in failed.stdout,(name,failed.stdout)
        receipt["rejections"].append({"case":name,"diagnostic":failed.stdout})
    for name,source in TRAPS.items():
        if selected and name not in selected: continue
        for level in ("-O0","-O2"):
            exe=compile_case(name,source,level);result=run(exe)
            if os.name=="nt":
                # LLVM trap is an illegal instruction (or debugger/fail-fast
                # trap), never an ordinary access violation nor poison exit.
                trapped=(result.returncode & 0xffffffff) in (0xc000001d,0x80000003,0xc0000409)
            else:
                trapped=result.returncode in {-signal.SIGILL,-signal.SIGABRT,-signal.SIGTRAP}
            assert trapped,(name,level,result.returncode,result.stdout)
            receipt["runtime_traps"].append({"case":name,"level":level,"exit":result.returncode})
    (root/"acceptance.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
    print(f"Heap array initialization: {len(receipt['runs'])} native executions, {len(receipt['rejections'])} source rejections, {len(receipt['runtime_traps'])} pre-allocation runtime traps PASS")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler",required=True,type=Path)
    parser.add_argument("--work",type=Path)
    parser.add_argument("--case",action="append",choices=list(POSITIVE)+list(NEGATIVE)+list(TRAPS))
    args=parser.parse_args()
    if args.work:
        root=args.work.resolve();root.mkdir(parents=True,exist_ok=False);verify(args.compiler.resolve(),root,args.case)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx-heap-array-") as tmp:
            verify(args.compiler.resolve(),Path(tmp),args.case)
