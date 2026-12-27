import io, os, pathlib, subprocess, tempfile, tarfile, zipfile
from build_plugin import BUILD, cp, compile_for, jdk
import argparse
p=argparse.ArgumentParser()
p.add_argument('--ide',type=pathlib.Path,required=True)
p.add_argument('--lsp4ij',type=pathlib.Path,required=True)
p.add_argument('--archive',type=pathlib.Path,required=True)
p.add_argument('--linux-archive',type=pathlib.Path)
a=p.parse_args()
out=pathlib.Path(tempfile.mkdtemp(prefix='sdk-security-',dir=BUILD))
fixtures=out/'bad';fixtures.mkdir()
for name,kind,target in [('traversal',tarfile.REGTYPE,'../../outside'),('absolute',tarfile.REGTYPE,'/bad'),('symlink',tarfile.SYMTYPE,'link'),('hardlink',tarfile.LNKTYPE,'link'),('fifo',tarfile.FIFOTYPE,'pipe')]:
    with tarfile.open(fixtures/(name+'.tar.gz'),'w:gz',format=tarfile.USTAR_FORMAT) as t:
        info=tarfile.TarInfo(target);info.type=kind
        if kind==tarfile.REGTYPE:info.size=1;t.addfile(info,io.BytesIO(b'x'))
        else:info.linkname='../outside';t.addfile(info)
with zipfile.ZipFile(fixtures/'zip-traversal.zip','w') as z:z.writestr('../../outside','bad')
with zipfile.ZipFile(fixtures/'zip-case-alias.zip','w') as z:z.writestr('A/x','one');z.writestr('a/y','two')
with tarfile.open(fixtures/'tar-case-alias.tar.gz','w:gz',format=tarfile.USTAR_FORMAT) as t:
    for name in ['Directory/x','directory/y']:
        e=tarfile.TarInfo(name);e.size=1;t.addfile(e,io.BytesIO(b'x'))
with zipfile.ZipFile(fixtures/'zip-link.zip','w') as z:
    e=zipfile.ZipInfo('link');e.create_system=3;e.external_attr=(0o120777<<16);z.writestr(e,'../outside')
classes=out/'classes';compile_for(a.ide,a.lsp4ij,classes,True)
subprocess.run([jdk(a.ide,'java'),'-XX:ActiveProcessorCount=2','-classpath',os.pathsep.join([str(classes),cp(a.ide,a.lsp4ij)]),'org.vyxlang.jetbrains.SdkSmoke',str(out),str(a.archive),str(fixtures)]+([str(a.linux_archive)] if a.linux_archive else []),check=True)
