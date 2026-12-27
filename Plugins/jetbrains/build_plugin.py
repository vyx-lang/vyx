"""Offline package builder using official installed IntelliJ SDK(s), no global install."""
import argparse, hashlib, io, os, shutil, subprocess, zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

HERE=Path(__file__).resolve().parent
BUILD=HERE/'build'
JAVA=sorted((HERE/'src/main/java').rglob('*.java'))
RES=HERE/'src/main/resources'
VERSION=ET.parse(RES/'META-INF/plugin.xml').getroot().findtext('version')

def jdk(ide,tool):
    executable=tool+('.exe' if os.name=='nt' else '')
    p=ide/'jbr'/'bin'/executable
    if not p.is_file():
        p=ide/'jbr'/'Contents'/'Home'/'bin'/executable
    if not p.is_file():raise SystemExit(f'Bundled JBR tool is missing: {p}')
    return str(p)

def cp(ide,lsp):
    return os.pathsep.join([str(ide/'lib'/'*'),str(lsp/'lib'/'*')])

def compile_for(ide,lsp,out,tests=False):
    if not (ide/'lib').is_dir() or not (lsp/'lib').is_dir():
        raise SystemExit('Pass a real IDE home and a compatible extracted LSP4IJ plugin directory.')
    out.mkdir(parents=True,exist_ok=True)
    files=JAVA if not tests else JAVA+sorted((HERE/'src/test/java').rglob('*.java'))
    cmd=[jdk(ide,'javac'),'-J-XX:ActiveProcessorCount=2','--release','21','-encoding','UTF-8','-classpath',cp(ide,lsp),'-d',str(out),*map(str,files)]
    subprocess.run(cmd,check=True)
    print('COMPILED:',ide)

def package(classes,output):
    def add(z,name,data):
        info=zipfile.ZipInfo(name.replace(os.sep,'/'),date_time=(2020,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
        z.writestr(info,data)
    payload=io.BytesIO()
    with zipfile.ZipFile(payload,'w') as jar:
        add(jar,'META-INF/MANIFEST.MF',b'Manifest-Version: 1.0\r\n\r\n')
        for root in (classes,RES):
            for file in sorted(root.rglob('*')):
                if file.is_file():add(jar,str(file.relative_to(root)),file.read_bytes())
    with zipfile.ZipFile(output,'w') as archive:
        add(archive,'vyx-jetbrains/lib/vyx-jetbrains.jar',payload.getvalue())
    print(f'PACKAGED: {output} ({output.stat().st_size} bytes) SHA256 {hashlib.sha256(output.read_bytes()).hexdigest()}')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ide',type=Path,required=True);p.add_argument('--lsp4ij',type=Path,required=True)
    p.add_argument('--verify-ide',type=Path,action='append',default=[])
    p.add_argument('--test-compiler',type=Path)
    p.add_argument('--test-adapter',type=Path)
    a=p.parse_args()
    # Fresh build subdirectories are unique; no deletion of external files.
    import tempfile
    BUILD.mkdir(exist_ok=True);out=Path(tempfile.mkdtemp(prefix='compile-',dir=BUILD))
    compile_for(a.ide,a.lsp4ij,out)
    package(out,BUILD/f'vyx-jetbrains-{VERSION}.zip')
    for index,ide in enumerate(a.verify_ide):
        compile_for(ide,a.lsp4ij,Path(tempfile.mkdtemp(prefix=f'verify-{index}-',dir=BUILD)))
    if a.test_compiler:
        testout=Path(tempfile.mkdtemp(prefix='test-',dir=BUILD));compile_for(a.ide,a.lsp4ij,testout,True)
        cmd=[jdk(a.ide,'java'),'-XX:ActiveProcessorCount=2','-Djava.awt.headless=true','-classpath',os.pathsep.join([str(testout),cp(a.ide,a.lsp4ij)]),
             'org.vyxlang.jetbrains.Smoke',str(a.test_compiler.resolve())]
        if a.test_adapter:cmd.append(str(a.test_adapter.resolve()))
        subprocess.run(cmd,check=True)
