"""Half-open range iteration and postfix temporary borrowing, in real native and comptime code."""
import argparse, os, subprocess, tempfile
from pathlib import Path

MANIFEST='''[project]
name="range_borrow"
default="app"
[targets.app]
kind="exe"
sources=["main.vyx"]
'''
GOOD='''module app;
fn endpoint(n:&mut i32,v:i32)->i32 { *n+=1; return v; }
fn sum_range(a:i32,b:i32)->i32 { var sum=0; for i in a..b { sum+=i; } return sum; }
fn control()->i32 {
    var sum=0;
    'outer: for i in 0..4 {
        for j in 0..5 {
            if(i==1){continue 'outer;}
            if(i==3){break 'outer;}
            if(j==2){continue;}
            if(j==4){break;}
            sum+=1;
        }
    }
    return sum;
}
static_assert(sum_range(-2,3)==0);
static_assert(sum_range(4,4)==0);
static_assert(sum_range(9,4)==0);
static_assert(control()==6);
struct A { value:i32 }
struct Wrapper { inner:A }
fn to_string(a:A)->String { format!("{}",a.value) }
fn main()->i32 {
    if(sum_range(-2,3)!=0 || sum_range(4,4)!=0 || sum_range(9,4)!=0 || control()!=6){return 1;}
    var calls=0;var sum=0;
    for i in endpoint(&mut calls,2)..endpoint(&mut calls,5) { sum+=i; }
    if(calls!=2 || sum!=9){return 2;}
    var count=0;for i in 254u8..255u8 { if(i!=254u8){return 3;}count+=1; }if(count!=1){return 4;}
    let a=A{value:42};let w=Wrapper{inner:A{value:19}};
    print(&a.to_string());print(" ");print(&w.inner.to_string());
    var s=String::new();s+=&format!(" {:.2}",2.5f32);print(&s);
    return 0;
}
'''
BAD=[('module app;fn main()->i32{for i in 3 {return i;}return 0;}','for-in requires an iterable or an integer range'),
     ('module app;fn main()->i32{for i in 1.0..3.0 {return 0;}return 0;}','range endpoints require'),
     ('module app;struct A{x:i32}fn show(a:A)->String{String::from("x")}fn bad()->&str{let a=A{x:1};return &a.show();}fn main()->i32{return 0;}','outlives')]

def run(compiler,root,env,command):
    return subprocess.run([str(compiler),command,'--manifest',str(root/'Vyx.toml'),'--target','app','-j','2'],cwd=root,env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=120)
def setup(root,src):
    root.mkdir();(root/'Vyx.toml').write_text(MANIFEST,encoding='utf-8');(root/'main.vyx').write_text(src,encoding='utf-8')
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--compiler',required=True,type=Path);p.add_argument('--clang');a=p.parse_args();env=dict(os.environ)
    if a.clang:env['VYX_CLANG']=a.clang
    compiler=a.compiler.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix='vyx-range-borrow-') as tmp:
        root=Path(tmp);good=root/'good';setup(good,GOOD);res=run(compiler,good,env,'run');assert res.returncode==0 and res.stdout=='42 19 2.50',(res.returncode,res.stdout,res.stderr)
        for i,(src,detail) in enumerate(BAD):
            folder=root/f'bad{i}';setup(folder,src);res=run(compiler,folder,env,'check');assert res.returncode!=0 and detail in res.stderr and 'main.vyx:' in res.stderr and 'String.vyx:' not in res.stderr,(detail,res.stdout,res.stderr)
    print('runtime/comptime integer ranges, one-time endpoints, continue/break, empty and integer edge, postfix/field UFCS borrow, source-site rejects: PASS',flush=True)
if __name__=='__main__':main()
