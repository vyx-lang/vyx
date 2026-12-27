"""Offline cross debug fixture. No target executable is run."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

SOURCE='''export "C" {
    fn entry() -> i32 {
        var value = 40;
        value += 2;
        return value;
    }
}
'''
ROOT=Path(__file__).resolve().parents[1]
ap=argparse.ArgumentParser()
for k in ('compiler','clang','dsymutil','dwarfdump'):
    ap.add_argument('--'+k,required=True,type=Path)
ap.add_argument('--work',type=Path,help='optional new directory to retain verification products')
ap.add_argument('--cross-only',action='store_true',help='omit direct linking and bundle checks')
args=ap.parse_args()
if args.work:
    work=args.work.resolve();work.mkdir(parents=True,exist_ok=False)
else:
    scratch=tempfile.TemporaryDirectory(prefix='vyx-debug-cross-')
    work=Path(scratch.name)
env=dict(os.environ,VYX_CLANG=str(args.clang),VYX_DSYMUTIL=str(args.dsymutil),VYX_STDLIB=str(ROOT/'stdlib'))
source=work/'source.vyx';source.write_text(SOURCE,encoding='utf-8')

def run(cmd, config=env, status=0):
    p=subprocess.run(list(map(str,cmd)),cwd=work,env=config,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=90)
    assert p.returncode==status,(cmd,p.returncode,p.stdout)
    return p.stdout

def target(triple,windows=False):
    return dict(env,VYX_TARGET_TRIPLE=triple,VYX_TARGET_LAYOUT=f'64,8,1,2,4,8,4,8,{int(windows)}',
                VYX_TARGET_FLAGS=json.dumps(['--target='+triple]))

for name,triple,windows,codeview in (
    ('gnu','x86_64-w64-windows-gnu',True,False),
    ('msvc','x86_64-pc-windows-msvc',True,True),
    ('apple','arm64-apple-macos12',False,False),
):
    config=target(triple,windows)
    ir=work/(name+'.ll');obj=work/(name+'.o')
    run([args.compiler,source,'--jobs','1','-g','--emit=llvm','-o',ir],config)
    text=ir.read_text(encoding='utf-8')
    assert ('CodeView' in text)==codeview,(triple,'wrong module debug flag')
    assert 'DICompileUnit' in text and 'DILocalVariable' in text
    run([args.compiler,source,'--jobs','1','-g','--emit=obj','-o',obj],config)
    data=obj.read_bytes()
    if codeview: assert b'.debug$S' in data,(triple,'missing CodeView section')
    else: assert b'debug_info' in data and b'debug_line' in data,(triple,'missing DWARF sections')
    print(triple,'actual',('CodeView' if codeview else 'DWARF'),'PASS',flush=True)

if not args.cross_only:
    obj=work/'apple.o';binary=work/'app';bundle=work/'app.dSYM'
    command=[args.compiler,'link','--triplet','arm64-apple-macos12','--kind','exe','-g',
             '--flag=-fuse-ld=lld','--flag=-nostdlib','--link-arg=-e','--link-arg=_entry',obj,'-o',binary]
    run(command)
    assert (bundle/'Contents/Info.plist').is_file()
    dwarf=bundle/'Contents/Resources/DWARF/app';assert dwarf.is_file() and dwarf.stat().st_size>0
    def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
    def verify():
        uuid=run([args.dwarfdump,'--uuid',binary,bundle]);ids=re.findall(r'UUID: ([0-9A-Fa-f-]+)',uuid)
        assert len(ids)==2 and ids[0]==ids[1],uuid
        lines=run([args.dwarfdump,'--debug-line',bundle]);assert 'source.vyx' in lines and re.search(r'0x[0-9a-f]+\s+[345]\s',lines),(uuid,lines)
        print(uuid.strip(),flush=True)
    verify()
    # Replacing an existing valid bundle works, but a missing dsymutil leaves
    # the prior binary+sidecar untouched instead of silently claiming success.
    run(command);verify()
    previous=(digest(binary),digest(dwarf))
    reserved_before=set(work.glob('*.debug-dir'))
    failed=subprocess.run(list(map(str,command)),cwd=work,env=dict(env,VYX_DSYMUTIL=str(work/'missing-dsymutil')),capture_output=True,timeout=90)
    assert failed.returncode!=0 and previous==(digest(binary),digest(dwarf)),failed
    assert set(work.glob('*.debug-dir'))==reserved_before,'failed-tool staging leak'
    # An unexpected user-added regular file and link in the existing bundle:
    # the entire old bundle must remain in the private backup, untouched.
    extra=bundle/'Contents/extra-user-file';extra.write_bytes(b'keep this')
    outside=work/'outside.txt';outside.write_bytes(b'outside')
    (bundle/'Contents/extra-link').symlink_to(outside)
    run(command);verify()
    backups=list(work.glob('*.debug-dir/previous.dSYM'))
    assert len(backups)==1,backups
    old=backups[0];assert (old/'Contents/extra-user-file').read_bytes()==b'keep this'
    assert (old/'Contents/extra-link').is_symlink() and outside.read_bytes()==b'outside'
    assert (old/'Contents/Resources/DWARF/app').is_file() and (old/'Contents/Info.plist').is_file()
    old_binary=old.parent/'previous-executable'
    assert old_binary.is_file() and (digest(old_binary),digest(old/'Contents/Resources/DWARF/app'))==previous
    old_uuid=run([args.dwarfdump,'--uuid',old_binary,old]);old_ids=re.findall(r'UUID: ([0-9A-Fa-f-]+)',old_uuid)
    assert len(old_ids)==2 and old_ids[0]==old_ids[1],old_uuid
    # Existing executable symlink/directory is not a valid output; never
    # publish its sidecar first, or overwrite a symlink's referent.
    guard=work/'guard';guard.mkdir()
    invalid=[*command[:-1],guard]
    failed=subprocess.run(list(map(str,invalid)),cwd=work,env=env,capture_output=True,timeout=90)
    assert failed.returncode!=0 and guard.is_dir() and not (work/'guard.dSYM').exists()
    guard_link=work/'guard-link';guard_link.symlink_to(outside)
    invalid=[*command[:-1],guard_link]
    failed=subprocess.run(list(map(str,invalid)),cwd=work,env=env,capture_output=True,timeout=90)
    assert failed.returncode!=0 and guard_link.is_symlink() and outside.read_bytes()==b'outside'
    assert not (work/'guard-link.dSYM').exists()
    # The emitted dSYM must not depend on the original object after linking.
    obj.unlink();verify()
    print('Mach-O direct link/dSYM UUID and line table, repeat publish, failed-tool output preservation, object removed: PASS')
