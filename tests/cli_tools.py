"""Native developer commands: byte preservation, true project checks and test execution."""
import argparse
import os
from pathlib import Path
import stat
import subprocess
import tempfile


def verify(compiler, root, env):
    def run(*args, cwd=root, data=None, status=0):
        p = subprocess.run([compiler, *args], cwd=cwd, input=data, env=env,
                           capture_output=True, timeout=180)
        assert p.returncode == status, (args, p.returncode, p.stdout, p.stderr)
        return p

    rough = ("/// UTF-8 文档\nfn keep<'a,T>(a:&'a T)->&'a T{return a;}\n"
             "/* outer /* nested */ untouched */\n"
             "fn main()->i32{var n=84;let a=\"${n>>1}: escaped \\n\";"
             "let c='界';// comment exactly\nif(n>1){n=n>>1;}return n;}\n").encode()
    reformatted = run('fmt', '-', data=rough).stdout
    assert b'fn main() -> i32 {\n    var n = 84;' in reformatted, reformatted
    for text in ("/// UTF-8 文档", "/* outer /* nested */ untouched */", '"${n>>1}: escaped \\n"', "'界'", "// comment exactly", "&'a T", 'n >> 1'):
        assert text.encode() in reformatted, (text, reformatted)
    assert run('fmt', '-', data=reformatted).stdout == reformatted
    assert run('fmt', '-', '--check', data=rough, status=1).stdout == b''
    run('fmt', '-', '--check', data=reformatted)
    crlf = rough.replace(b'\n', b'\r\n')
    crlf_result = run('fmt', '-', data=crlf).stdout
    assert b'\r\n' in crlf_result and b'\n' not in crlf_result.replace(b'\r\n', b'')
    assert run('fmt', '-', data=crlf_result).stdout == crlf_result
    assert b'\n  var n' in run('fmt', '-', '--indent', '2', data=rough).stdout
    source = root / 'source space.vyx'; source.write_bytes(rough)
    old_time = source.stat().st_mtime_ns
    result = run('fmt', '--stdout', source.name)
    assert result.stdout == reformatted and source.read_bytes() == rough
    diff = run('fmt', '--diff', source.name, status=1).stdout
    assert b'--- ' in diff and b'+++ ' in diff and b'@@ -' in diff and b'-fn main()' in diff and b'+fn main()' in diff
    assert source.read_bytes() == rough and source.stat().st_mtime_ns == old_time
    # In-place mode validates the entire batch before changing any source.
    invalid = root / 'z.vyx'; invalid.write_text('fn broken() {')
    run('fmt', source.name, invalid.name, status=1)
    assert source.read_bytes() == rough
    invalid.unlink()
    if os.name != 'nt':
        source.chmod(0o640)
    run('fmt', source.name)
    assert source.read_bytes() == reformatted
    if os.name != 'nt':
        assert stat.S_IMODE(source.stat().st_mode) == 0o640
    formatted_time = source.stat().st_mtime_ns
    run('fmt', source.name); run('fmt', '--check', source.name)
    assert source.stat().st_mtime_ns == formatted_time
    # Atomic replacement of one hardlink must never silently skip the other selected name.
    hard_a = root / 'hard-a.vyx'; hard_b = root / 'hard-b.vyx'; hard_a.write_bytes(rough)
    try:
        os.link(hard_a, hard_b)
    except OSError:
        pass
    else:
        run('fmt', hard_a.name, hard_b.name)
        assert hard_a.read_bytes() == hard_b.read_bytes() == reformatted
        run('fmt', '--check', hard_a.name, hard_b.name)
    # Source level check must reject ownership and types, without writing products.
    run('check', source.name)
    invalid.write_text('fn wrong()->i32 {return true;}')
    run('check', invalid.name, status=1)
    invalid.write_text('fn wrong()->i32 {let x=String::from("a");let y=x;return str_len(&x);}')
    run('check', invalid.name, status=1)
    invalid.unlink()
    # Formatter safety is stronger than lexical acceptance: real execution must agree.
    raw = root / 'raw.vyx'; raw.write_bytes(rough)
    for p, artifact in ((raw, 'raw.exe'), (source, 'formatted.exe')):
        run(p.name, '--emit=exe', '-o', artifact)
        out = subprocess.run([root / artifact], cwd=root, env=env, capture_output=True, timeout=30)
        assert out.returncode == 42 and out.stdout == b'', (p, out.returncode, out.stdout, out.stderr)

    project = root / 'project space'; src = project / 'src'; nested = src / 'nested'; nested.mkdir(parents=True)
    (project / '.vyx').mkdir(); ignored = project / '.vyx' / 'generated.vyx'; ignored.write_bytes(b'fn generated()->i32{return 0;}')
    other = project / 'other.vyx'; other.write_bytes(b'fn private_fn()->i32{return 7;}')
    lib = src / 'lib.vyx'; lib.write_bytes(b'module lib; pub fn answer()->i32{return 42;}')
    header = src / 'helper.h'; header.write_text('#define HELPER_VALUE 0\n')
    native = src / 'helper.c'; native_source = '#include "helper.h"\nint helper(void) {return HELPER_VALUE;}'
    native.write_text(native_source)
    good = nested / 'good.vyx'; good.write_bytes(b'module good;use lib;fn main()->i32{if(answer()==42){return 0;}return 3;}')
    fail = project / 'failure.vyx'; fail.write_bytes(b'module failure;fn main()->i32{return 7;}')
    args_probe = project / 'args-probe.vyx'
    args_probe.write_text('module args_probe; use std.args; fn main()->i32 {let args=Args::all(); '
                          'if(args.len()!=5){return 21;} '
                          'if(args.at(1).as_str()!=""||args.at(2).as_str()!="a;b"||'
                          'args.at(3).as_str()!="--filter"||args.at(4).as_str()!="a b"){return 22;}return 0;}')
    manifest = project / 'Vyx.toml'
    manifest.write_text('''[project]
name = "tool_project"
default = "app"
[dependencies]
args = "std:args"
[targets.lib]
kind = "static"
sources = ["src/lib.vyx", "src/helper.c"]
[targets.app]
sources = ["other.vyx"]
[targets.a_good]
sources = ["src/nested/[g]ood.vyx"]
deps = ["lib"]
test = true
[targets.b_bad]
sources = ["failure.vyx"]
test = true
[targets.args_probe]
sources = ["args-probe.vyx"]
deps = ["args"]
test = false
''')
    unused = root / 'outside.vyx'; unused.write_bytes(rough)
    link = nested / 'link.vyx'
    try:
        link.symlink_to(unused)
    except OSError:
        link = None
    # fmt and doc only touch manifest-selected source sets, not dependencies or generated files.
    run('fmt', '--target', 'a_good', cwd=project)
    assert good.read_bytes().startswith(b'module good;\nuse lib;\n') and b'answer() == 42' in good.read_bytes()
    assert lib.read_bytes().endswith(b'{return 42;}') and other.read_bytes().endswith(b'{return 7;}')
    assert ignored.read_bytes() == b'fn generated()->i32{return 0;}' and unused.read_bytes() == rough
    if link:
        run('fmt', str(link), status=1)
        link.unlink()
    outside_dir = root / 'outside'; outside_dir.mkdir(); external = outside_dir / 'outside.vyx'; external.write_bytes(rough)
    linked_dir = project / 'linked'
    try:
        linked_dir.symlink_to(outside_dir, target_is_directory=True)
    except OSError:
        pass
    else:
        old_manifest = manifest.read_text()
        manifest.write_text(old_manifest + '\n[targets.linked]\nsources = ["linked/**/*.vyx"]\n')
        run('fmt', '--target', 'linked', cwd=project, status=1)
        run('fmt', str(linked_dir) + os.sep, status=1)
        manifest.write_text(old_manifest + '\n[targets.linked]\nsources = ["linked/outside.vyx"]\n')
        run('fmt', '--target', 'linked', cwd=project, status=1)
        assert external.read_bytes() == rough
        manifest.write_text(old_manifest)
        linked_dir.unlink()
    # Find nearest manifest while invoked from a source subdirectory.
    run('fmt', '--check', '--target', 'a_good', cwd=nested)
    # Project checking uses checked interface DAG and native syntax, never a machine-code artifact.
    run('check', '--target', 'a_good', '-j2', cwd=project)
    state = project / '.vyx' / 'build'
    assert list(state.rglob('*.vyi')) and not list(state.rglob('*.ll')) and not list(state.rglob('*.obj'))
    assert not list(state.rglob('*.exe')) and not list(state.rglob('*.a')) and not list(state.rglob('*.o'))
    assert list(state.rglob('*.checked')), list(state.rglob('*'))
    native.write_text('int helper(void) {not valid C!}')
    run('check', '--target', 'a_good', '-j2', cwd=project, status=1)
    native.write_text(native_source)
    run('check', '--target', 'a_good', '-j2', cwd=project)
    header.write_text('#define HELPER_VALUE invalid C!\n')
    run('check', '--target', 'a_good', '-j2', cwd=project, status=1)
    header.write_text('#define HELPER_VALUE 0\n')
    old = good.read_bytes(); good.write_bytes(b'module good;use lib;fn main()->i32{return unknown();}')
    run('check', '--target', 'a_good', '-j2', cwd=project, status=1); good.write_bytes(old)
    run('check', '--target', 'a_good', '-j2', cwd=project)
    report = run('test', '--target', 'a_good', '-j2', cwd=project).stderr
    assert b'PASS a_good' in report and b'1 passed, 0 failed' in report, report
    products = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in state.rglob('*')
                if p.is_file() and 'work' in p.parts and p.suffix in ('.o', '.obj', '.ll', '.exe', '.a', '.lib')}
    assert products
    run('check', '--target', 'a_good', '-j2', cwd=project)
    assert all((p.read_bytes(), p.stat().st_mtime_ns) == previous for p, previous in products.items())
    report = run('test', '-j2', cwd=project, status=1).stderr
    assert b'PASS a_good' in report and b'FAIL b_bad (exit 7)' in report and b'1 passed, 1 failed' in report, report
    report = run('test', '--target', 'b_bad', '--target', 'a_good', '--fail-fast', '-j2', cwd=project, status=1).stderr
    assert b'FAIL b_bad (exit 7)' in report and b'1 not run' in report and b'PASS a_good' not in report, report
    run('test', '--target', 'lib', '-j2', cwd=project, status=1)
    run('test', '--target', 'a_good', '--artifact-file', str(good), cwd=project, status=1)
    assert b'PASS args_probe' in run('test', '--target', 'args_probe', '-j2', '--', '', 'a;b', '--filter', 'a b', cwd=project).stderr
    run('new', 'fresh')
    run('fmt', '--check', cwd=root / 'fresh')

    print('fmt: lossless + idempotent + safe file writes; check: source and project DAG; test: selected/default/failure/summary')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--compiler', type=Path, required=True); ap.add_argument('--clang')
    args = ap.parse_args(); env = os.environ.copy()
    if args.clang: env['VYX_CLANG'] = args.clang
    with tempfile.TemporaryDirectory(prefix='vyxc cli tools ') as temp:
        verify(args.compiler.resolve(), Path(temp), env)
