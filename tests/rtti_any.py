"""Real RTTI and type-erased Any ownership, ABI and failure regressions."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PROJECT = '''[project]
name="any_core"
default="app"
[dependencies]
any="std:any"
[targets.provider]
kind="static"
sources=["provider.vyx"]
deps=["any"]
[targets.other]
kind="static"
sources=["other.vyx"]
deps=["any"]
[targets.app]
kind="exe"
sources=["main.vyx"]
deps=["any","provider","other"]
'''
SINGLE = '''[project]
name="any_negative"
default="app"
[dependencies]
any="std:any"
[targets.app]
kind="exe"
sources=["main.vyx"]
deps=["any"]
'''


def checked(command, cwd, env, expected=0, diagnostic=None):
    result = subprocess.run([str(x) for x in command], cwd=cwd, env=env,
                            capture_output=True, text=True, timeout=180)
    if expected is None:
        assert result.returncode != 0, (command, result)
    else:
        assert result.returncode == expected, (command, result)
    if diagnostic:
        assert re.search(diagnostic, result.stderr + result.stdout, re.I), result
    return result


def verify(compiler, clang, root):
    env = dict(os.environ, VYX_PROJECT_ENGINE="native", VYX_CLANG=str(clang),
               VYX_FRONTEND_JOBS="1", VYX_MLIR_JOBS="1", VYX_COLOR="never")
    env.setdefault("VYX_STDLIB", str(REPO / "stdlib"))
    # Test true direct compiler and both optimization pipelines, including
    # static_assert, metadata, unevaluated calls and non-instantiated branches.
    for level in ("-O0", "-O2"):
        out=root / ("rtti" + level + (".exe" if os.name=="nt" else ""))
        checked([compiler, HERE/"rtti.vyx", level, "--emit=exe", "-o", out],root,env)
        checked([out],root,env,42)
    project=root/"valid";project.mkdir()
    (project/"Vyx.toml").write_text(PROJECT,encoding="utf-8")
    for source,destination in (("stdlib_any.vyx","main.vyx"),("stdlib_any_provider.vyx","provider.vyx"),("stdlib_any_other.vyx","other.vyx")):
        shutil.copyfile(HERE/source,project/destination)
    for level in ("-O0","-O2"):
        result=checked([compiler,"run","--manifest",project/"Vyx.toml",level,"-j1","-q"],project,env)
        assert result.stdout.strip()=="Any PASS all scalar/String/array, cross-module, borrows and drops=4",result
        print(level,"Any actual program:",result.stdout.strip(),flush=True)
    # A type-erased owner cannot silently store a stack loan, raw pointer,
    # opaque callable, or an aggregate hiding one. Nor can get() outlive it.
    negatives={
        "borrowed":('let a=42i32;let value=Any::new(&a);return 0;',r"Any requires a fully owned"),
        "pointer":('var a=42i32;let ptr=ptr_from_ref(&mut a);let value=ptr as Any;return 0;',r"Any requires a fully owned|array pointer"),
        "cast_borrow":('let value=42i32 as Any;let x=value as &i32;return 0;',r"Any requires a fully owned"),
        "moved":('let value=42i32 as Any;let x=value as i32;let again=value as i32;return 0;',r"moved"),
        "borrow_blocks_move":('let value=42i32 as Any;let view=value.get::<i32>();let x=value as i32;return match view{case Some(v)=>*v,case None=>0,};',r"borrow|moved"),
        "nested_borrow":('let a=42i32;let value=(&a,1i32) as Any;return 0;',r"Any requires a fully owned"),
        "nested_pointer":('var a=42i32;let ptr=ptr_from_ref(&mut a);let value=(ptr,1i32) as Any;return 0;',r"Any requires a fully owned|array pointer"),
        "readonly":('var value=typeof::<i32>();value.typeSize=0;return 0;',r"type metadata is read-only"),
    }
    for name,(body,diagnostic) in negatives.items():
        folder=root/name;folder.mkdir();(folder/"Vyx.toml").write_text(SINGLE,encoding="utf-8")
        (folder/"main.vyx").write_text("module any_negative;use std.any;fn main()->i32{"+body+"}\n",encoding="utf-8")
        result=checked([compiler,"build","--manifest",folder/"Vyx.toml","-j1","-q"],folder,env,None,diagnostic)
        print("negative",name,"PASS:",result.stderr.splitlines()[0],flush=True)
    folder=root/"wrong_cast";folder.mkdir();(folder/"Vyx.toml").write_text(SINGLE,encoding="utf-8")
    (folder/"main.vyx").write_text("module wrong_cast;use std.any;fn main()->i32{let value=42i32 as Any;let wrong=value as u32;return 0;}\n",encoding="utf-8")
    result=checked([compiler,"run","--manifest",folder/"Vyx.toml","-j1","-q"],folder,env,None,r"Any type mismatch")
    print("wrong typed runtime cast PASS (nonzero exit)",result.returncode,flush=True)
    print("RTTI and Any: O0/O2, static branch, safe cross-module owned erasure, negative casts and borrows PASS",flush=True)


if __name__ == "__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--compiler",type=Path,required=True);parser.add_argument("--clang",type=Path,required=True)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-rtti-any-") as directory:
        verify(args.compiler.resolve(),args.clang.resolve(),Path(directory))
