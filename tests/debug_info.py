"""Verify that -g is real native LLVM debug information without an external debugger."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile


SOURCE = '''struct Pair { left:i32, right:i32 }
fn add(a:i32,b:i32)->i32 {
    var counter=a+b;
    let pair=Pair { left:a, right:b };
    counter += pair.left - a + 1;
    return counter;
}
fn main()->i32 { return add(20,21); }
'''


def run(compiler, *args, cwd):
    p = subprocess.run([str(compiler), *map(str,args)], cwd=cwd, capture_output=True, timeout=90)
    assert p.returncode == 0, (p.stdout, p.stderr)


def verify(compiler, root):
    source=root/'native-debug.vyx'; source.write_text(SOURCE,encoding='utf-8')
    ir=root/'debug.ll'; plain=root/'plain.ll'
    run(compiler, source, '-g', '--emit=llvm', '-o', ir, cwd=root)
    run(compiler, source, '--emit=llvm', '-o', plain, cwd=root)
    text=ir.read_text(encoding='utf-8'); baseline=plain.read_text(encoding='utf-8')
    for required in ('!DICompileUnit(', '!DISubprogram(name: "add"', '!DILexicalBlock(',
                     '!DILocalVariable(name: "a", arg: 1', '!DILocalVariable(name: "b", arg: 2',
                     '!DILocalVariable(name: "counter"', '!DILocalVariable(name: "pair"',
                     '!DICompositeType(tag: DW_TAG_structure_type', '!DIDerivedType(tag: DW_TAG_member',
                     'llvm.dbg.value', 'llvm.dbg.declare', 'native-debug.vyx'):
        assert required in text, required
    assert re.search(r'!DILocation\(line: 5, column: \d+',text),text[-5000:]
    assert 'DICompileUnit' not in baseline and 'DILocalVariable' not in baseline
    executable=root/('debug.exe' if os.name=='nt' else 'debug')
    run(compiler, source, '-g', '--emit=exe', '-o', executable, cwd=root)
    assert subprocess.run([str(executable)], cwd=root, timeout=15).returncode == 42
    if os.name=='nt':
        assert 'CodeView' in text
        pdb=Path(str(executable)+'.pdb')
        assert pdb.read_bytes().startswith(b'Microsoft C/C++ MSF'),pdb
    else:
        assert 'Debug Info Version' in text and 'CodeView' not in text
        # Native DWARF is represented by debug sections in the real object;
        # Clang/LLVM need not set an explicit Dwarf Version module flag.
        obj=root/'native-debug.o'
        run(compiler, source, '-g', '--emit=obj', '-o', obj, cwd=root)
        data=obj.read_bytes()
        assert b'debug_info' in data and b'debug_line' in data, obj
    print('native LLVM debug metadata, actual executable exit 42, and native debug format PASS')


if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--compiler',type=Path,required=True);args=ap.parse_args()
    with tempfile.TemporaryDirectory(prefix='vyx-native-debug-') as folder:
        verify(args.compiler.resolve(),Path(folder))
