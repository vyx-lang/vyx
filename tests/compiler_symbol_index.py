"""Direct regression for compiler-internal symbol indexing and scope semantics."""
import argparse,os,subprocess,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler",type=Path,required=True)
    p.add_argument("--collections",type=Path,required=True)
    p.add_argument("--buffers",type=Path,required=True)
    args=p.parse_args()
    env=dict(os.environ,VYX_STDLIB=str(ROOT/"stdlib"),VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1")
    with tempfile.TemporaryDirectory(prefix="vyx symbol index ") as tmp:
        exe=Path(tmp)/("index.exe" if os.name=="nt" else "index")
        r=subprocess.run([str(args.compiler.resolve()),str(ROOT/"tests/compiler_symbol_index.vyx"),"--interface",str(args.collections.resolve()),
            "--interface",str(args.buffers.resolve()),"--emit=exe","-O2","-o",str(exe)],cwd=tmp,env=env,capture_output=True,text=True,timeout=120)
        assert r.returncode==0,r.stderr
        r=subprocess.run([str(exe)],cwd=tmp,env=env,capture_output=True,text=True,timeout=10)
        assert r.returncode==42,(r.returncode,r.stderr)
    print("Symbol index shadowing, collision lookup, fork/rollback/set/re-name and aliased table verified")
