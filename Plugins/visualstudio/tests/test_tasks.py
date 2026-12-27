"""Test Open Folder task templates by expanding their documented macros and running real SDK commands."""
import argparse, json, os, pathlib, subprocess, tempfile
p=argparse.ArgumentParser();p.add_argument('--compiler',required=True,type=pathlib.Path);p.add_argument('--clang',required=True,type=pathlib.Path);a=p.parse_args()
compiler=a.compiler.resolve();env=dict(os.environ,VYX_COMPILER=str(compiler),VYX_CLANG=str(a.clang.resolve()))
root=pathlib.Path(__file__).resolve().parent.parent
tasks=json.loads((root/'templates/tasks.vs.json').read_text())['tasks']
with tempfile.TemporaryDirectory(prefix='vyx visualstudio task ') as temp:
 base=pathlib.Path(temp);manifest=base/'Vyx.toml'
 manifest.write_text('[project]\nname="vs_task_test"\ndefault="app"\n[targets.app]\nsources=["main.vyx"]\ntest = true\n',encoding='utf-8')
 (base/'main.vyx').write_text('module vs_task_test;\nfn main()->i32 { return 0; }\n',encoding='utf-8')
 for t in tasks:
  assert t['appliesTo']=='Vyx.toml'
  command=t['command'].replace(chr(36)+'{env.VYX_COMPILER}',str(compiler))
  args=[x.replace(chr(36)+'{file}',str(manifest)).strip('"') for x in t['args']]
  result=subprocess.run([command,*args],env=env,cwd=base,capture_output=True,text=True,timeout=90)
  print(t['taskName'],result.returncode,result.stdout,result.stderr)
  assert result.returncode==0
 exe=base/'hello.exe'
 subprocess.run([str(compiler),str(base/'main.vyx'),'-g','--emit=exe','-o',str(exe)],cwd=base,env=env,check=True,timeout=90)
 assert exe.is_file() and exe.read_bytes()[:2]==b'MZ' and (exe.with_suffix('.pdb').exists() or pathlib.Path(str(exe)+'.pdb').exists())
 assert subprocess.run([str(exe)]).returncode==0
 print('Visual Studio native launch fixture: executable/PDB generated, exit 0')
