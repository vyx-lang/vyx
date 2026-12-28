"""Exact mixed integer domains, checked conversion, FrequencyArray and editor/C boundaries."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile

from lsp import Client

HERE=Path(__file__).resolve().parent
MIXED=r"""
const UMAX=340282366920938463463374607431768211455u128;
const IMAX=170141183460469231731687303715884105727i128;
const IMIN=-170141183460469231731687303715884105728i128;
fn kind(x:u128)->i32{return 1;}
fn kind(x:i128)->i32{return 2;}
fn range_kind(x:u8)->i32{return 8;}
fn range_kind(x:u16)->i32{return 16;}
fn context(a:u64,b:u32,c:u8,d:i8)->u128 {let result:u128=a+b+c+d;return result;}
fn natural(a:u64,b:i64)->i128 {return a+b;}
fn unsigned(a:u128,b:i8)->u128{return a+b;}
fn signed(a:u128,b:i8)->i128{return a+b;}
fn subtract(a:u128,b:i8)->u128{return a-b;}
fn multiply(a:u128,b:i8)->i128{return a*b;}
fn divide(a:u128,b:i8)->u128{return a/b;}
fn remainder(a:u128,b:i8)->u128{return a%b;}
fn signed_divide(a:u128,b:i8)->i128{return a/b;}
fn signed_remainder(a:i128,b:u8)->i128{return a%b;}

fn old_wrap(a:u8,b:u8)->u8{return a+b;}
fn old_uncontexted_wrap(a:u16,b:u8)->u16{let result=a+b;return result;}
fn signed_context(a:u128,b:u128)->i128{return a-b;}
fn unsigned_context(a:i128,b:i128)->u128{return a+b;}
fn narrow(x:u128)->u8{return x;}
fn into_unsigned(x:i128)->u128{return x;}
fn into_signed(x:u128)->i128{return x;}
const C:u128=18446744073709551615u64+4294967295u32+255u8+(-128i8);
const D:i128=1u128+(-2i8);
static_assert(C==18446744078004519037u128 && D==-1i128);
const E:u128=IMAX+1i128;const F:i128=0u128-1u128;
static_assert(E==170141183460469231731687303715884105728u128 && F==-1i128);
fn main()->i32 {
    if(context(18446744073709551615u64,4294967295u32,255u8,-128i8)!=18446744078004519037u128){return 1;}
    if(context(0u64,2u32,1u8,-2i8)!=1u128){return 2;}
    if(natural(18446744073709551615u64,-1i64)!=18446744073709551614i128){return 3;}
    let inferred=20u128+(-3i8);
    if(kind(inferred)!=1 || inferred!=17u128 || unsigned(UMAX,-1i8)!=UMAX-1u128){return 4;}
    if(signed(1u128,-2i8)!=-1i128 || subtract(0u128,-1i8)!=1u128 || multiply(2u128,-3i8)!=-6i128){return 5;}
    if(!(-1i128<0u128) || !(UMAX>IMAX) || !(IMIN<UMAX) || !(0i128==0u128) || UMAX==-1i128){return 6;}
    if(old_wrap(255u8,1u8)!=0u8 || narrow(255u128)!=255u8 || into_unsigned(42i128)!=42u128 || into_signed(42u128)!=42i128){return 7;}
    if((-1i128 as u128)!=UMAX || (UMAX as i128)!=-1i128 || (256u128 as u8)!=0u8 || (-1i8 as u8)!=255u8){return 8;}
    var count=0i32;
    for i in (UMAX-3u128)..UMAX {if(i>=UMAX){return 9;}count+=1;}
    if(count!=3){return 10;}
    count=0;for j in IMIN..(IMIN+3i128){if(j<IMIN){return 11;}count+=1;}
    if(count!=3){return 12;}
    if(divide(7u128,3i8)!=2u128 || remainder(7u128,3i8)!=1u128 || remainder(7u128,-3i8)!=1u128 || signed_divide(7u128,-3i8)!=-2i128 || signed_remainder(-7i128,3u8)!=-1i128){return 13;}
    count=0;var sum=0u16;
    for small in 254u8..256u16 {if(range_kind(small)!=16){return 14;}count+=1;sum+=small;}
    if(count!=2 || sum!=509u16){return 15;}
    count=0;for wide in 0..3u128 {if(kind(wide)!=1){return 16;}count+=1;}
    if(count!=3){return 17;}
    let grouped:u128=(-3i8)+20u128;
    if(grouped!=17u128 || unsigned_context(IMAX,1i128)!=E || signed_context(0u128,1u128)!=F || old_uncontexted_wrap(65535u16,1u8)!=0u16){return 18;}
    // Either side of the native-u64 fast-path boundary must remain exact.
    if(divide(18446744073709551615u128,3i8)!=6148914691236517205u128 || remainder(18446744073709551615u128,3i8)!=0u128){return 19;}
    if(divide(18446744073709551616u128,3i8)!=6148914691236517205u128 || remainder(18446744073709551616u128,3i8)!=1u128 || divide(UMAX,1i8)!=UMAX){return 20;}
    if(signed_divide(9223372036854775808u128,-1i8)!=-9223372036854775808i128){return 21;}
    return 42;
}
"""
FREQUENCY=r"""
struct FrequencyArray<T> where T: Integer {pub data:*T,pub size:u128,private freqed:bool}
impl<T> FrequencyArray<T> where T: Integer {
    pub fn new(data:*T,size:u128)->Self{return Self{data:data,size:size,freqed:false};}
    pub fn toFreq(&mut self)->void {
        let B:u128=self.size+1;
        for i in 0u128..self.size {let s=self.data[i]%B;self.data[s]+=B;}
        self.freqed=true;
    }
    pub fn deFreq(&mut self)->void {
        if(!self.freqed){return;}let B=self.size+1;
        for i in 0u128..self.size {self.data[i]=self.data[i]%B;}
        self.freqed=false;
    }
    pub fn getFreq(&self,index:u128)->u128 {
        if(!self.freqed){return 0;}let B=self.size+1;return self.data[index]/B;
    }
}
extern "C" {fn calloc(count:usize,size:usize)->rawptr;fn free(address:rawptr)->void;}
fn exercise<T>(p:*T)->i32 where T: Integer {
    p[0]=1;p[1]=1;p[2]=2;p[3]=3;p[4]=3;p[5]=3;p[6]=0;p[7]=7;
    var f=FrequencyArray::<T>::new(p,8u128);
    f.toFreq();
    if(f.size!=8u128 || f.data!=p || f.getFreq(0)!=1 || f.getFreq(1)!=2 || f.getFreq(2)!=1 || f.getFreq(3)!=3 || f.getFreq(4)!=0 || f.getFreq(5)!=0 || f.getFreq(6)!=0 || f.getFreq(7)!=1){return 1;}
    f.deFreq();
    if(f.getFreq(3)!=0 || p[0]!=1 || p[1]!=1 || p[2]!=2 || p[3]!=3 || p[4]!=3 || p[5]!=3 || p[6]!=0 || p[7]!=7){return 2;}
    return 0;
}
fn step<T>(v:T)->T where T: Integer {return v+1;}
fn main()->i32 {
    let a=calloc(8usize,sizeof::<u32>()) as *u32;let b=calloc(8usize,sizeof::<u128>()) as *u128;
    if(a==null || b==null){return 1;}
    if(exercise(a)!=0 || exercise(b)!=0){return 2;}
    free(a as rawptr);free(b as rawptr);
    if(step(1i8)!=2i8 || step(1i16)!=2i16 || step(1i32)!=2i32 || step(1i64)!=2i64 || step(1i128)!=2i128 || step(1isize)!=2isize){return 3;}
    if(step(1u8)!=2u8 || step(1u16)!=2u16 || step(1u32)!=2u32 || step(1u64)!=2u64 || step(1u128)!=2u128 || step(1usize)!=2usize){return 4;}
    return 42;
}
"""
FFI_C=r"""
/* By-value C integers remain <=64 bits. The 128-bit storage travels through
   an explicit pointer and little-endian octet encoding, not a guessed ABI. */
unsigned long long fill_wide(unsigned long long hi,unsigned long long lo,void *dst) {
    unsigned char *p=(unsigned char*)dst;
    for(int i=0;i<8;i++){p[i]=(unsigned char)(lo>>(8*i));p[8+i]=(unsigned char)(hi>>(8*i));}
    return hi^lo;
}
"""
FFI=r"""
extern "C" {fn fill_wide(hi:u64,lo:u64,dst:rawptr)->u64;}
fn main()->i32 {
    var word:u128=0;
    if(fill_wide(0x123456789abcdef0u64,0xfedcba9876543210u64,ptr_from_ref(&mut word) as rawptr)!=0xece8ece0ece8ece0u64){return 1;}
    if(word!=0x123456789abcdef0fedcba9876543210u128){return 2;}
    return 42;
}
"""
NEGATIVE={
    "constant_unsigned_negative":('const BAD:u128=1u128+(-2i8);',r"range|overflow|negative|representable|conversion"),
    "constant_negative_quotient":('const BAD:u128=7u128/(-3i8);',r"range|overflow|negative|representable|conversion"),
    "constant_unsigned_overflow":('const BAD:u128=340282366920938463463374607431768211455u128+1u8;',r"range|overflow|representable"),
    "constant_narrowing":('const BAD:u8=256u128;',r"range|overflow|representable|conversion|type mismatch"),
    "constant_signed_overflow":('const BAD:i128=340282366920938463463374607431768211455u128;',r"range|overflow|representable|conversion|type mismatch"),
    "integer_float":('fn f<T>(x:T)->T where T:Integer{return x;} fn bad()->f32{return f(1.0f32);}',r"Integer|constraint|bound|overload|trait"),
    "integer_bool":('fn f<T>(x:T)->T where T:Integer{return x;} fn bad()->bool{return f(true);}',r"Integer|constraint|bound|overload|trait"),
    "integer_char":("fn f<T>(x:T)->T where T:Integer{return x;} fn bad()->char{return f('x');}",r"Integer|constraint|bound|overload|trait"),
    "integer_record":('struct Fake{n:i32} fn f<T>(x:T)->T where T:Integer{return x;} fn bad()->Fake{return f(Fake{n:1});}',r"Integer|constraint|bound|overload|trait"),
    "integer_sealed_impl":('struct Fake{n:i32} impl Integer for Fake{} fn f<T>(x:T)->T where T:Integer{return x;} fn bad()->Fake{return f(Fake{n:1});}',r"Integer|sealed|constraint|bound|trait|impl"),
    "ffi_parameter_128":('extern "C" {fn c_bad(x:u128)->i32;} fn main()->i32{return c_bad(0u128);}',r"unsupported C ABI parameter"),
    "ffi_result_128":('extern "C" {fn c_bad()->i128;} fn main()->i32{return c_bad() as i32;}',r"unsupported C ABI result"),
}
TRAPS={
    "unsigned_negative":'fn f(a:u128,b:i8)->u128{return a+b;} fn main()->i32{return f(1u128,-2i8) as i32;}',
    "unsigned_overflow":'fn f(a:u128,b:u8)->u128{return a+b;} fn main()->i32{return f(340282366920938463463374607431768211455u128,1u8) as i32;}',
    "mixed_multiply_overflow":'fn f(a:i128,b:i8)->i128{return a*b;} fn main()->i32{return f(170141183460469231731687303715884105727i128,2i8) as i32;}',
    "wide_zero_divisor":'fn f(a:u128,b:u128)->u128{return a/b;} fn main()->i32{return f(7u128,0u128) as i32;}',
    "mixed_zero_remainder":'fn f(a:u128,b:i8)->u128{return a%b;} fn main()->i32{return f(7u128,0i8) as i32;}',
    "unsigned_negative_quotient":'fn f(a:u128,b:i8)->u128{return a/b;} fn main()->i32{return f(7u128,-3i8) as i32;}',
    "negative_range_endpoint":'fn f(start:i8,end:u128)->i32{var n=0;for x in start..end{n+=1;}return n;} fn main()->i32{return f(-1i8,3u128);}',
    "implicit_narrowing":'fn f(x:u128)->u8{return x;} fn main()->i32{return f(256u128) as i32;}',
    "implicit_signed_to_unsigned":'fn f(x:i128)->u128{return x;} fn main()->i32{return f(-1i128) as i32;}',
    "implicit_unsigned_to_signed":'fn f(x:u128)->i128{return x;} fn main()->i32{return f(340282366920938463463374607431768211455u128) as i32;}',
    "checked_negative_pointer_index":'fn f(p:*i32,index:i128)->i32{return p[index];} fn main()->i32{var a=[7,8];let p=ptr_from_ref(&mut a[0]);return f(p,-1i128);}',
    "checked_pointer_index":'fn f(p:*i32,index:u128)->i32{return p[index];} fn main()->i32{var a=[7,8];let p=ptr_from_ref(&mut a[0]);return f(p,340282366920938463463374607431768211455u128);}',
}


def verify_lsp(compiler,root,env):
    source="module numeric;\nfn compute(a:u64,b:u32,c:u8,d:i8)->u128{let result:u128=a+b+c+d;return result;}\n"
    uri=(root/"numeric-lsp.vyx").as_uri();client=Client(compiler,root,env)
    try:
        init=client.request(1,"initialize",{"processId":None,"rootUri":root.as_uri(),"capabilities":{}});assert "result" in init,init
        client.notify("initialized",{})
        client.notify("textDocument/didOpen",{"textDocument":{"uri":uri,"languageId":"vyx","version":1,"text":source}})
        assert client.diagnostics(uri,1)==[]
        col=source.splitlines()[1].rindex("result")
        hover=client.request(2,"textDocument/hover",{"textDocument":{"uri":uri},"position":{"line":1,"character":col}})["result"]
        assert hover and "u128" in hover["contents"]["value"],hover
        bad="module numeric;\nconst BAD:u128=1u128+(-2i8);\nfn main()->i32{return 0;}\n"
        client.notify("textDocument/didChange",{"textDocument":{"uri":uri,"version":2},"contentChanges":[{"text":bad}]})
        diagnostics=client.diagnostics(uri,2)
        assert diagnostics and re.search(r"range|overflow|negative|representable|conversion",str(diagnostics),re.I),diagnostics
        assert client.request(3,"shutdown")["result"] is None;client.notify("exit");assert client.proc.wait(timeout=10)==0
    finally:client.close()


def verify(compiler,clang,root,baseline=False):
    env=dict(os.environ,VYX_CLANG=str(clang),VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1")
    env["TEMP"]=env["TMP"]=env["TMPDIR"]=str(root)
    report={"runs":[],"rejections":[],"traps":[],"lsp":False}
    def call(*args):return subprocess.run(list(map(str,args)),cwd=root,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
    if baseline:
        p=call(compiler,HERE/"numeric_frequency_original.vyx","--jobs","1","--emit=mir")
        assert p.returncode==1 and "error[" in p.stdout and "invalid buffer handle" not in p.stdout,(p.returncode,p.stdout)
        (root/"baseline-diagnostic.txt").write_text(p.stdout,encoding="utf-8");print(p.stdout);return
    csource=root/"wide.c";csource.write_text(FFI_C,encoding="utf-8");cobj=root/("wide.obj" if os.name=="nt" else "wide.o")
    built=call(clang,"-O2","-c",csource,"-o",cobj);assert built.returncode==0,built.stdout
    def compile_case(name,source,level,link=()):
        path=root/(name+".vyx");path.write_text(source,encoding="utf-8")
        exe=root/(name+"-"+level[1:]+(".exe" if os.name=="nt" else ""))
        p=call(compiler,path,"--jobs","1",level,"--emit=exe",*link,"-o",exe)
        assert p.returncode==0 and exe.is_file(),(name,level,p.returncode,p.stdout)
        return exe
    cases={"mixed":MIXED,"frequency_original":(HERE/"numeric_frequency_original.vyx").read_text(encoding="utf-8"),"frequency_generic":FREQUENCY,"ffi":FFI}
    for name,source in cases.items():
        for level in ("-O0","-O2"):
            exe=compile_case(name,source,level,("--link-obj",cobj) if name=="ffi" else ())
            p=call(exe);assert p.returncode==42,(name,level,p.returncode,p.stdout)
            report["runs"].append({"case":name,"level":level,"sha256":hashlib.sha256(exe.read_bytes()).hexdigest(),"exit":p.returncode})
    for name,(source,regex) in NEGATIVE.items():
        path=root/(name+".vyx");path.write_text(source,encoding="utf-8")
        p=call(compiler,path,"--jobs","1","--emit=mir")
        assert p.returncode==1 and "error[" in p.stdout and re.search(regex,p.stdout,re.I),(name,p.returncode,p.stdout)
        assert "invalid buffer handle" not in p.stdout,(name,p.stdout)
        report["rejections"].append({"case":name,"diagnostic":p.stdout})
    for name,source in TRAPS.items():
        for level in ("-O0","-O2"):
            p=call(compile_case(name,source,level))
            trapped=((p.returncode&0xffffffff) in (0xc000001d,0x80000003,0xc0000409)) if os.name=="nt" else p.returncode in (-signal.SIGILL,-signal.SIGABRT,-signal.SIGTRAP)
            assert trapped,(name,level,p.returncode,p.stdout)
            report["traps"].append({"case":name,"level":level,"exit":p.returncode})
    verify_lsp(compiler,root,env);report["lsp"]=True
    (root/"acceptance.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(f"Mixed integer domains: {len(report['runs'])} native executions, {len(NEGATIVE)} source rejections, {len(report['traps'])} runtime traps, LSP PASS")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler",required=True,type=Path);parser.add_argument("--clang",required=True,type=Path)
    parser.add_argument("--work",type=Path);parser.add_argument("--baseline",action="store_true")
    args=parser.parse_args()
    if args.work:
        root=args.work.resolve();root.mkdir(parents=True,exist_ok=False);verify(args.compiler.resolve(),args.clang.resolve(),root,args.baseline)
    else:
        with tempfile.TemporaryDirectory(prefix="vyx-numeric-mixed-") as tmp:verify(args.compiler.resolve(),args.clang.resolve(),Path(tmp),args.baseline)
