"""Exact short-circuit reflection, indexed-name collisions, and Any type witnesses."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PROJECT = """[project]
name="reflection_lookup"
default="app"
[dependencies]
std="std:std"
[targets.app]
kind="exe"
sources=["main.vyx"]
deps=["std"]
"""


def fnv32(text):
    h=2166136261
    for byte in text.encode("utf-8"):
        h=((h^byte)*16777619)&0xffffffff
    return h


def checked(command, cwd, env, expected=0):
    result=subprocess.run([str(x) for x in command],cwd=cwd,env=env,
                          capture_output=True,text=True,timeout=180)
    assert result.returncode==expected,(command,result)
    return result


def source():
    # These distinct names collide on the full FNV-1a32, not just a bucket.
    collision=("col_a9sjugslz3wl","col_sd1a2mif93h1")
    assert fnv32(collision[0])==fnv32(collision[1])==0x5f127fb6
    sizes=(1,2,3,4,5,7,8,9,15,16,17,31,32,33,63,64,65)
    names=[chr(97+i)+"x"*(n-1) for i,n in enumerate(sizes)]
    names += list(collision)+[f"field_{i:03}" for i in range(45)]
    methods=[f"method_{i:03}" for i in range(48)]+list(collision)
    records=["@[reflect] private secret:i32", "pub plain:i32"]
    for i,name in enumerate(names):
        migration='@[migrate("1.0.0","2.0.0","old_field")] ' if i==0 else ""
        records.append(f"@[reflect] {migration}pub {name}:i32")
    lines=['@[version("2.0.0")] module reflection_lookup;','use std.reflect;',
           'struct Large{'+','.join(records)+'}',
           'struct Small{@[reflect] pub one:i32}',
           'impl Large{'+''.join(f'@[reflect] pub fn {name}(&self)->i32{{return {i};}}' for i,name in enumerate(methods))+'@[reflect] private fn hidden(&self)->i32{return 0;}@[reflect] pub fn duplicate(&self,n:i32)->i32{return n;}@[reflect] pub fn duplicate(&self,b:bool)->i32{return 0;}'+ '}',
           'fn field_lookup(key:&str)->i32{return Type.of(Large).findField(key);}',
           'fn method_lookup(key:&str)->i32{return Type.of(Large).findMethod(key);}',
           'fn canonical(found:Option<MemberInfo<Large>>)->i32{return match found{case Some(row)=>row.id,case None=>-1,};}',
           'fn main()->i32{let f=fields::<Large>();let m=methods::<Large>();let fi=indexedFields::<Large>();let mi=indexedMethods::<Large>();',
           f'if(f.count()!={len(names)}||fi.count()!=f.count()||mi.count()!=m.count()){{return 1;}}',
           'let small=indexedFields::<Small>();let empty=indexedFields::<i32>();if(small.count()!=1||empty.count()!=0){return 2;}if(match empty.find("x"){case Some(_)=>true,case None=>false,}){return 3;}',
           'if(field_lookup("secret")!=0||canonical(fi.find("secret"))!=-1||canonical(f.find("plain"))!=-1||canonical(mi.find("hidden"))!=-1){return 4;}',
           'if(field_lookup("old_field")!=2||canonical(fi.find("old_field"))!=2||canonical(f.find("old_field"))!=2){return 5;}',
           'if(canonical(mi.find("duplicate"))!=method_lookup("duplicate")){return 6;}']
    for i,name in enumerate(names):
        # Each key owns runtime storage and is then borrowed from an offset of
        # one, including odd/un-aligned starts and exact-boundary last byte.
        lines.append(f'{{let storage=String::from("_{name}");let key=storage.as_str().slice(1usize,storage.len());if(field_lookup(key)!={i+2}||canonical(fi.find(key))!={i+2}||canonical(f.find(key))!={i+2}){{return 7;}}}}')
    for name in methods:
        lines.append(f'{{let storage=String::from("_{name}");let key=storage.as_str().slice(1usize,storage.len());let id=method_lookup(key);if(id<0||canonical(mi.find(key))!=id||canonical(m.find(key))!=id){{return 8;}}}}')
    for miss in ('','not_a_member','field_999','a\\0','b3',collision[0]+'x',names[-1][:-1],"旧字段x"):
        lines.append(f'{{let storage=String::from("{miss}");let key=storage.as_str();if(field_lookup(key)!=-1||method_lookup(key)!=-1||canonical(fi.find(key))!=-1||canonical(mi.find(key))!=-1){{return 9;}}}}')
    lines += ['var seen=0;for row in fi.iter(){if(canonical(f.at(seen))!=row.id){return 10;}seen+=1;}if(seen!=f.count()){return 11;}','print("Reflection exact lookup and collision PASS\\n");return 0;}']
    return "\n".join(lines)+"\n"


def metadata_test():
    # Append a private-module fixture to an isolated source copy, not to the
    # SDK. All fabricated descriptors share the real i32 hash; no payload is
    # present, so neither mismatch nor success may reinterpret memory.
    lines=[(HERE.parent/"stdlib/any/Any.vyx").read_text(encoding="utf-8"),"fn main()->i32{"]
    cases=[('correct','"xi".slice(1usize,2usize)','"xi32".slice(1usize,4usize)','typeof::<i32>().typeSize','typeof::<i32>().alignSize',True),
           ('wrong_abi','"j"','typeof::<i32>().typeName','typeof::<i32>().typeSize','typeof::<i32>().alignSize',False),
           ('wrong_name','typeof::<i32>().abiName','"u32"','typeof::<i32>().typeSize','typeof::<i32>().alignSize',False),
           ('wrong_size','typeof::<i32>().abiName','typeof::<i32>().typeName','8usize','typeof::<i32>().alignSize',False),
           ('wrong_align','typeof::<i32>().abiName','typeof::<i32>().typeName','typeof::<i32>().typeSize','8usize',False)]
    for name,abi,typename,size,align,expected in cases:
        lines.append(f'static let {name}=AnyMetadata{{identity:typeof::<i32>().typeid,spelling:{abi},name:{typename},bytes:{size},alignment:{align}}};')
        if name=="correct":
            lines.append('if((correct.spelling.as_ptr() as rawptr)==(typeof::<i32>().abiName.as_ptr() as rawptr)||(correct.name.as_ptr() as rawptr)==(typeof::<i32>().typeName.as_ptr() as rawptr)){return 13;}')
        lines.append(f'{{let probe=Any{{payload:null,metadata:ptr_from_ref(&{name}),destroy:destroy_any::<i32>}};if(probe.is::<i32>()!={str(expected).lower()}){{return 12;}}}}')
    lines.append('print("Any exact-hash-collision fallback PASS\\n");return 0;}')
    return "\n".join(lines)+"\n"


def verify(compiler, clang, root):
    env=dict(os.environ,VYX_PROJECT_ENGINE="native",VYX_CLANG=str(clang),
             VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1",VYX_COLOR="never")
    env.setdefault("VYX_STDLIB",str(HERE.parent/"stdlib"))
    (root/"Vyx.toml").write_text(PROJECT,encoding="utf-8")
    (root/"main.vyx").write_text(source(),encoding="utf-8")
    test=root/"metadata_collision.vyx";test.write_text(metadata_test(),encoding="utf-8")
    for opt in ("-O0","-O2"):
        result=checked([compiler,"run",opt,"-j1","-q"],root,env)
        assert "Reflection exact lookup and collision PASS" in result.stdout,result
        exe=root/("metadata"+opt+(".exe" if os.name=="nt" else ""))
        checked([compiler,test,opt,"--emit=exe","-o",exe],root,env)
        result=checked([exe],root,env)
        assert "Any exact-hash-collision fallback PASS" in result.stdout,result
        print(opt,"exact literal spans, migration aliases/UTF-8 misses, overloads, full 32-bit collision and exact Any fallback PASS",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--compiler",type=Path,required=True);parser.add_argument("--clang",type=Path,required=True);args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-reflection-lookup-") as directory:
        verify(args.compiler.resolve(),args.clang.resolve(),Path(directory))
