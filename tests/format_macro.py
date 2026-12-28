"""Native format! runtime and diagnostic regression; all sources are isolated."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

MANIFEST = '''[project]
name="format_macro"
default="app"
[targets.app]
kind="exe"
sources=["main.vyx"]
'''
GOOD = '''module app;
fn step(n: &mut i32) -> i32 { *n += 1; return *n; }
fn main() -> i32 {
    var n=0;
    let word=String::from("中文");
    let s=format!("{{{}}} {} {:.2} {:.0} {}",word,step(&mut n),-1.375f64,4.25f32,step(&mut n));
    if (s.as_str()!="{中文} 1 -1.38 4 2" || word.as_str()!="中文" || n!=2) { return 1; }
    let literal=format!("{{literal}}",);
    let empty=format!("");
    if (literal.as_str()!="{literal}" || empty.len()!=0) { return 2; }
    var result=String::new();
    result += &format!("{:.2} ",1.25f32);
    result += &format!("{}",true);
    if (result.as_str()!="1.25 true") { return 3; }
    let large=format!("{:.2}",1e100f64);
    if (large.len()<100) { return 4; }
    print(&result);
    return 0;
}
'''
BAD = [
    ('format!("{}")', 'missing argument'),
    ('format!("{}",1,2)', 'surplus argument'),
    ('format!("{:.33}",1.0)', 'precision must be'),
    ('format!("{:.2}",1)', 'floating-point argument'),
    ('format!("{:.}",1.0)', 'decimal precision'),
    ('format!("}")', 'unmatched'),
    ('format!("{x}")', 'placeholder'),
    ('format!(1)', 'string literal'),
]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler',type=Path,required=True)
    p.add_argument('--clang')
    args=p.parse_args()
    exe=args.compiler.resolve(strict=True)
    env=dict(os.environ)
    if args.clang: env['VYX_CLANG']=args.clang
    with tempfile.TemporaryDirectory(prefix='vyx-format-macro-') as tmp:
        root=Path(tmp)
        (root/'Vyx.toml').write_text(MANIFEST,encoding='utf-8')
        source=root/'main.vyx'
        source.write_text(GOOD,encoding='utf-8')
        cmd=[str(exe),'run','--manifest',str(root/'Vyx.toml'),'--target','app','-j','2']
        r=subprocess.run(cmd,cwd=root,env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=120)
        assert r.returncode==0,(r.stdout,r.stderr)
        assert '1.25 true' in r.stdout,(r.stdout,r.stderr)
        for case,message in BAD:
            source.write_text('module app;\nfn main()->i32 {let s='+case+';return 0;}\n',encoding='utf-8')
            r=subprocess.run([str(exe),'check','--manifest',str(root/'Vyx.toml'),'--target','app','-j','2'],cwd=root,env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=90)
            assert r.returncode!=0 and message in (r.stdout+r.stderr),(case,r.returncode,r.stdout,r.stderr)
        print('format! mixed types, borrowed strings, escaped braces, fixed precision, native run and 8 checked diagnostics PASS')

if __name__=='__main__':main()