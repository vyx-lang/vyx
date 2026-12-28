"""Native project progress: real completion, cache, errors and stdout contracts."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

PROGRESS = re.compile(r"^\[(\d+)/(\d+)\] (.+) \[(\d+)\.(\d{3}) ms\]$", re.MULTILINE)
ANSI = re.compile(r"\x1b\[[0-9;]*m")
TARGET_REPORT = re.compile(r"^Target (.+)\noutput: (.+)\nDuration: (\d+\.\d{3}) ms$",re.MULTILINE)
COMMAND_TOTAL = re.compile(r"^Total: (\d+\.\d{3}) ms$",re.MULTILINE)


def reports(stderr, names=None):
    text=ANSI.sub("",stderr)
    matches=list(TARGET_REPORT.finditer(text))
    total=list(COMMAND_TOTAL.finditer(text))
    assert len(total)==1 and matches,stderr
    assert all(m.end()<total[0].start() for m in matches),stderr
    progress=list(PROGRESS.finditer(text))
    if progress:assert progress[-1].end()<matches[0].start(),stderr
    result=[(m.group(1),Path(m.group(2)),float(m.group(3))) for m in matches]
    if names is not None:assert [name for name,_,_ in result]==names,result
    assert all(duration>0 and duration<=float(total[0].group(1)) and path.is_file()
               for _,path,duration in result),result
    assert float(total[0].group(1))>0,stderr
    return result,float(total[0].group(1))


def rows(stderr):
    return [(int(n), int(total), label) for n, total, label, ms, fractional in PROGRESS.findall(ANSI.sub("", stderr))]


def sequence(lines, *, complete=True):
    assert lines, lines
    totals = {total for _, total, _ in lines}
    assert len(totals) == 1, lines
    assert all(1 <= n <= total for n, total, _ in lines), lines
    assert [n for n, _, _ in lines] == list(range(1,len(lines)+1)), lines
    if complete:
        assert lines[-1][0] == lines[-1][1], lines


def verify_include_search(compiler, root, env):
    # A depfile from an earlier successful compile does not encode missing
    # higher-priority include candidates. The real preprocessor must discover
    # them again before deciding that an object can be reused.
    project=root/"include-search";project.mkdir();first=project/"first";second=project/"second";first.mkdir();second.mkdir()
    (second/"value.h").write_text("#define VALUE 11\n",encoding="utf-8")
    (project/"Vyx.toml").write_text('[project]\nname="include_search"\ndefault="app"\n[targets.app]\nkind="exe"\nsources=["main.vyx","helper.c"]\n',encoding="utf-8")
    (project/"main.vyx").write_text('module include_search; extern "C" {fn get_number()->i32;} fn main()->i32 {print("${get_number()}\\n");return 0;}\n',encoding="utf-8")
    (project/"helper.c").write_text('#include <value.h>\n#if __has_include(<feature.h>)\n#include <feature.h>\n#else\n#define FEATURE 0\n#endif\nint get_number(void){return VALUE+FEATURE;}\n',encoding="utf-8")
    e=dict(env,CFLAGS=f'-I"{first.as_posix()}" -I"{second.as_posix()}"')
    def build(state,ok=True):
        r=subprocess.run([str(compiler),"build","-j1","--build-dir",str(state)],cwd=project,env=e,capture_output=True,text=True,timeout=120)
        assert (r.returncode==0)==ok,r
        if not ok:return r,None
        sequence(rows(r.stderr));exe=Path(r.stdout.strip());return r,int(subprocess.check_output([exe],text=True).strip())
    state=project/"incremental";cold,actual=build(state);assert actual==11
    for i,expected in enumerate((11,22,122,11)):
        if i==1:(first/"value.h").write_text("#define VALUE 22\n",encoding="utf-8")
        if i==2:(first/"feature.h").write_text("#define FEATURE 100\n",encoding="utf-8")
        if i==3:(first/"value.h").unlink();(first/"feature.h").unlink()
        warm,w=build(state);clean,c=build(project/f"clean-{i}")
        assert (w,c)==(expected,expected),(i,w,c,warm,clean)
        if i==0:assert all(label.startswith("Cache ") for _,_,label in rows(warm.stderr)),warm.stderr
        else:assert any(label.startswith("Compile ") and "helper.c" in label for _,_,label in rows(warm.stderr)),warm.stderr
        print(f"include search cache state {i}: warm={w}, clean={c}")
    # A failed dependency preprocessor must never authorize reuse of an old
    # executable. The actual compile owns the missing-header diagnostic.
    (second/"value.h").unlink();failed,_=build(state,ok=False)
    assert "value.h" in failed.stderr and not failed.stdout.strip(),failed
    (second/"value.h").write_text("#define VALUE 11\n",encoding="utf-8");_,restored=build(state);assert restored==11


def verify(compiler, root, clang=None):
    src = root / "src"
    src.mkdir()
    (root / "Vyx.toml").write_text("""[project]
name = "progress"
default = "app"
[targets.lib]
kind = "static"
sources = ["src/left.vyx", "src/right.vyx", "src/helper.c"]
[targets.app]
sources = ["src/main.vyx"]
deps = ["lib"]
[targets.probe]
kind = "object"
sources = ["src/probe.vyx"]
[targets.smoke]
sources = ["src/smoke.vyx"]
test = true
""", encoding="utf-8")
    left = src / "left.vyx"
    left.write_text('module left; extern "C" {fn native_value()->i32;} pub fn answer()->i32{return native_value()+1;}\n', encoding="utf-8")
    (src / "right.vyx").write_text('module right; pub fn other()->i32{return 1;}\n', encoding="utf-8")
    header=src/"helper.h";header.write_text("#define NATIVE_VALUE 40\n",encoding="utf-8")
    (src / "helper.c").write_text('#include "helper.h"\nint native_value(void){return NATIVE_VALUE;}\n', encoding="utf-8")
    (src / "main.vyx").write_text('module app; use left; use right; fn main()->i32 { print("${answer()+other()}\\n"); return 0; }\n', encoding="utf-8")
    (src / "probe.vyx").write_text('module probe; pub fn size()->usize{return sizeof::<usize>();}\n', encoding="utf-8")
    (src / "smoke.vyx").write_text('module smoke; fn main()->i32{return 0;}\n', encoding="utf-8")

    poison = root / "do-not-launch-cmake"
    env = dict(os.environ, VYX_PROJECT_ENGINE="native", VYX_CMAKE=str(poison), VYX_NINJA=str(poison))
    if clang:
        env["VYX_CLANG"] = str(clang)

    env.pop("NO_COLOR",None);env.pop("VYX_COLOR",None);env.pop("VYX_BUILD_OUTPUT",None)
    def cli(*args, ok=True, extra=None):
        e=dict(env);e.update(extra or {})
        result = subprocess.run([str(compiler), *map(str, args)], cwd=root, env=e,
                                capture_output=True, text=True, timeout=120)
        assert (result.returncode == 0) == ok, (args, result.returncode, result.stdout, result.stderr)
        assert str(poison) not in result.stderr and not rows(result.stdout), (args, result.stdout, result.stderr)
        return result

    def artifact_stdout(result, expected):
        lines = result.stdout.splitlines()
        assert len(lines) == 1 and Path(lines[0]).is_absolute() and Path(lines[0]).resolve() == expected.resolve(), result.stdout

    receipt = root / "receipt.txt"
    cold = cli("build", "-j4", "--artifact-file", receipt)
    product = Path(receipt.read_text(encoding="utf-8").strip())
    assert product.is_absolute() and product.is_file(), cold
    artifact_stdout(cold, product)
    initial = rows(cold.stderr);sequence(initial)
    for verb in ("Compile ", "Archive ", "Link "):
        assert any(label.startswith(verb) for _, _, label in initial), cold.stderr
    for file in ("left", "right", "helper.c"):
        assert any(file in label for _, _, label in initial), cold.stderr
    assert "project backend=native" not in cold.stderr and "jobs executed" not in cold.stderr, cold.stderr
    assert reports(cold.stderr,["app"])[0][0][1].resolve()==product.resolve()
    assert "work sum" not in cold.stderr and "cache validation" not in cold.stderr
    assert subprocess.run([product], capture_output=True, text=True).stdout.strip() == "42"

    stamp = product.stat().st_mtime_ns
    hot = cli("build", "-j4", "--artifact-file", receipt)
    cached = rows(hot.stderr);sequence(cached)
    assert len(cached) == len(initial) and all(label.startswith("Cache ") and " to " in label for _,_,label in cached), hot.stderr
    assert reports(hot.stderr,["app"])[0][0][1].resolve()==product.resolve()
    assert "0 executed" not in hot.stderr and "cache validation" not in hot.stderr,hot.stderr
    human=cli("build","--build-output","summary","-j2")
    assert not human.stdout and reports(human.stderr,["app"])[0][0][1].resolve()==product.resolve(),human
    assert human.stderr.count(TARGET_REPORT.search(human.stderr).group(2))==1,human.stderr
    via_ide=cli("build","-j2",extra={"VYX_BUILD_OUTPUT":"summary"});assert not via_ide.stdout and reports(via_ide.stderr,["app"])
    paths=cli("build","--build-output","paths","-j2",extra={"VYX_BUILD_OUTPUT":"summary"});artifact_stdout(paths,product);reports(paths.stderr,["app"])
    quiet_human=cli("build","--build-output","summary","-q");artifact_stdout(quiet_human,product);assert not quiet_human.stderr,quiet_human
    if os.name!="nt":
        # Exercise actual isatty behavior, not just the explicit override.
        import errno,pty
        master,slave=pty.openpty()
        try:
            process=subprocess.Popen([str(compiler),"build","-j1"],cwd=root,env=env,stdout=slave,stderr=subprocess.PIPE)
            os.close(slave);slave=None
            _,error=process.communicate(timeout=120);assert process.returncode==0,error
            try: terminal_bytes=os.read(master,65536)
            except OSError as exc:
                if exc.errno!=errno.EIO:raise
                terminal_bytes=b""
            assert not terminal_bytes,terminal_bytes
            reports(error.decode("utf-8"),["app"])
        finally:
            if slave is not None:os.close(slave)
            os.close(master)
    bad_output=cli("build","--build-output","invalid",ok=False);assert "--build-output" in bad_output.stderr+bad_output.stdout and "summary" in bad_output.stderr+bad_output.stdout
    bad_env=cli("build",extra={"VYX_BUILD_OUTPUT":"invalid"},ok=False);assert "VYX_BUILD_OUTPUT" in bad_env.stderr+bad_env.stdout
    assert "\x1b" not in cold.stderr+hot.stderr
    forced=cli("build","--color","always","-j2");assert "\x1b[1;33mCache" in forced.stderr and "\x1b" not in forced.stdout;sequence(rows(forced.stderr))
    disabled=cli("build","--color","always","-j2",extra={"NO_COLOR":"1"});assert "\x1b" not in disabled.stderr;sequence(rows(disabled.stderr))
    plain=cli("build","--color","never","-j2");assert "\x1b" not in plain.stderr
    assert product.stat().st_mtime_ns == stamp
    artifact_stdout(hot, product)

    # Changing a header's bytes while restoring its timestamp must still
    # invalidate the actual C compile, not simply print a fabricated Cache.
    original_header=header.read_text(encoding="utf-8");header_stamp=header.stat()
    header.write_text(original_header.replace("40","41"),encoding="utf-8")
    os.utime(header,ns=(header_stamp.st_atime_ns,header_stamp.st_mtime_ns))
    header_changed=cli("build","-j2");sequence(rows(header_changed.stderr))
    assert any(label.startswith("Compile ") and "helper.c" in label for _,_,label in rows(header_changed.stderr)),header_changed.stderr
    assert subprocess.run([product],capture_output=True,text=True).stdout.strip()=="43"
    header.write_text(original_header,encoding="utf-8");os.utime(header,ns=(header_stamp.st_atime_ns,header_stamp.st_mtime_ns))
    restored=cli("build","-j2");assert any(label.startswith("Compile ") and "helper.c" in label for _,_,label in rows(restored.stderr)),restored.stderr
    assert subprocess.run([product],capture_output=True,text=True).stdout.strip()=="42"

    left.write_text(left.read_text().replace("+1", "+2"), encoding="utf-8")
    changed = cli("build", "-j4")
    incremental = rows(changed.stderr);sequence(incremental)
    compiled = [label for _, _, label in incremental if label.startswith("Compile ")]
    assert any("left" in label for label in compiled) and not any("right" in label or "helper.c" in label for label in compiled), changed.stderr
    assert subprocess.run([product], capture_output=True, text=True).stdout.strip() == "43"
    run = cli("run", "-q", "-j4")
    assert run.stdout.strip() == "43" and not rows(run.stderr) and not TARGET_REPORT.search(run.stderr), run
    quiet = cli("build", "--quiet", "-j4")
    artifact_stdout(quiet, product)
    assert not rows(quiet.stderr) and not TARGET_REPORT.search(quiet.stderr) and not COMMAND_TOTAL.search(quiet.stderr), quiet
    verbose = cli("build", "-v", "-j4")
    assert "project backend=native" in (verbose.stdout+verbose.stderr) and "jobs executed 0" in (verbose.stdout+verbose.stderr), verbose
    artifact_stdout(verbose, product)
    assert "ABI tasks:" in verbose.stderr and "0 executed" in verbose.stderr and "cache validation" in verbose.stderr,verbose.stderr
    reports(verbose.stderr,["app"])
    verbose_run = cli("run", "--verbose", "-j2")
    assert verbose_run.stdout.strip() == "43" and "project backend=native" in verbose_run.stderr, verbose_run
    quiet_cold = cli("build", "-q", "--build-dir", root / "quiet-state", "-j2")
    cold_path = Path(quiet_cold.stdout.strip())
    assert cold_path.is_absolute() and cold_path.is_file() and cold_path.resolve() != product.resolve(), quiet_cold
    artifact_stdout(quiet_cold, cold_path)
    assert not rows(quiet_cold.stderr), quiet_cold
    for command in ("build", "run", "test", "check"):
        help_text = cli(command,"--help").stdout
        assert "--verbose" in help_text and "--quiet" in help_text and "--color" in help_text, help_text
        conflict = cli(command, "--verbose", "--quiet", ok=False)
        assert "verbose" in conflict.stderr.lower() + conflict.stdout.lower() and "quiet" in conflict.stderr.lower() + conflict.stdout.lower()
    tested = cli("test", "-q", "-j2")
    assert not rows(tested.stderr), tested
    checked = cli("check", "-j4")
    sequence(rows(checked.stderr))
    assert any(label.startswith("Check ") for _, _, label in rows(checked.stderr)), checked.stderr
    assert not checked.stdout.strip(), checked.stdout
    metadata = cli("metadata")
    assert isinstance(json.loads(metadata.stdout), dict) and not rows(metadata.stderr), metadata

    old = left.read_text(); left.write_text('module left; pub fn answer()->i32{return missing_name;}\n', encoding="utf-8")
    failed = cli("build", "-j1", ok=False)
    bad_rows = rows(failed.stderr)
    assert "missing_name" in failed.stdout + failed.stderr, failed
    assert not any("left" in label and label.startswith("Compile ") for _, _, label in bad_rows), failed.stderr
    assert not failed.stdout.strip() and not TARGET_REPORT.search(failed.stderr) and not COMMAND_TOTAL.search(failed.stderr), failed
    quiet_failed = cli("build", "-q", ok=False)
    assert "missing_name" in quiet_failed.stdout + quiet_failed.stderr and not rows(quiet_failed.stderr)
    left.write_text(old, encoding="utf-8")
    # A real compiler success followed by a native undefined symbol must
    # report the failing link's target, not emit a successful Link progress
    # line or the retained artifact from an earlier successful invocation.
    helper = src / "helper.c"
    old_helper=helper.read_text(encoding="utf-8")
    helper.write_text('extern int missing_link_symbol(void); int native_value(void){return missing_link_symbol();}\n',encoding="utf-8")
    broken_link=cli("build","-j2",ok=False)
    assert "missing_link_symbol" in broken_link.stderr and "Link app" in broken_link.stderr and "failed (exit " in broken_link.stderr, broken_link.stderr
    assert not any(label.startswith("Link app") for _,_,label in rows(broken_link.stderr)), broken_link.stderr
    assert not broken_link.stdout.strip() and not TARGET_REPORT.search(broken_link.stderr) and not COMMAND_TOTAL.search(broken_link.stderr), broken_link
    helper.write_text(old_helper,encoding="utf-8")

    # Select a dependency itself, its dependent, and an unrelated executable.
    # All reports must wait for successful completion and follow selection order,
    # not the topological link order. The app and lib start from the same
    # dependency closure; actual app completion is strictly later.
    multi=cli("build","--target","smoke","--target","app","--target","lib","--build-output","summary","-j4")
    assert not multi.stdout and "work sum" not in multi.stderr,multi
    selected,total=reports(multi.stderr,["smoke","app","lib"])
    assert selected[1][2]>selected[2][2] and len({v for _,_,v in selected})>1,(selected,total)
    assert subprocess.check_output([selected[1][1]],text=True).strip()=="43"
    multi_hot=cli("build","--target","smoke","--target","app","--target","lib","--build-output","summary","-j4")
    hot_selected,hot_total=reports(multi_hot.stderr,["smoke","app","lib"])
    assert hot_selected[1][2]>hot_selected[2][2] and all(label.startswith("Cache ") for _,_,label in rows(multi_hot.stderr)),multi_hot.stderr
    print("Target durations cold:",[(name,duration) for name,_,duration in selected],"Total:",total)
    print("Target durations hot:",[(name,duration) for name,_,duration in hot_selected],"Total:",hot_total)
    # If any later target fails, do not publish successful-looking earlier
    # summaries or paths. Existing stale artifacts are not reported as success.
    smoke=src/"smoke.vyx";old_smoke=smoke.read_text(encoding="utf-8")
    smoke.write_text('module smoke; fn main()->i32{return unknown_summary_symbol;}',encoding="utf-8")
    failure=cli("build","--target","app","--target","smoke","--build-output","summary",ok=False)
    assert not failure.stdout and not TARGET_REPORT.search(failure.stderr) and not COMMAND_TOTAL.search(failure.stderr),failure
    smoke.write_text(old_smoke,encoding="utf-8")
    matrix = root / "matrix.json"
    triples = ("x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu")
    cross = cli("build", "--target", "probe", "--triplet", triples[0], "--triplet", triples[1], "--artifact-manifest", matrix, "-j2")
    assert all(triple in cross.stderr for triple in triples), cross.stderr
    groups = []
    for item in rows(cross.stderr):
        if not groups or groups[-1][-1][0] == groups[-1][-1][1]:
            groups.append([])
        groups[-1].append(item)
    assert len(groups) == 2, cross.stderr
    for group in groups:
        sequence(group)
    entries = json.loads(matrix.read_text(encoding="utf-8"))["artifacts"]
    output_paths = [Path(line) for line in cross.stdout.splitlines()]
    assert len(output_paths) == 2 and all(path.is_absolute() and path.is_file() for path in output_paths), cross.stdout
    assert {path.resolve() for path in output_paths} == {Path(entry["primary"]).resolve() for entry in entries}, cross.stdout
    actual = {entry["requested_triplet"]: Path(entry["primary"]).read_bytes() for entry in entries}
    assert set(actual) == set(triples)
    report_entries,_=reports(cross.stderr,[f"probe ({triple})" for triple in triples])
    assert [path.resolve() for _,path,_ in report_entries]==[path.resolve() for path in output_paths]
    # Explicit mixed pairs group by ABI for execution; the final human report
    # must restore the user's original interleaved backend selection order.
    # probe is a real freestanding object; use another object target so both
    # foreign target groups need no foreign CRT or system linker.
    (src/"probe2.vyx").write_text('module probe2; pub fn size2()->usize{return sizeof::<usize>();}',encoding="utf-8")
    manifest=root/"Vyx.toml";document=manifest.read_text(encoding="utf-8")
    manifest.write_text(document+'\n[targets.probe2]\nkind="object"\nsources=["src/probe2.vyx"]\n',encoding="utf-8")
    export=root/"exports"
    interleaved=cli("build","--backend",f"probe@{triples[0]}","--backend",f"probe@{triples[1]}","--backend",f"probe2@{triples[0]}","--output-dir",export,"--build-output","summary","-j2")
    mixed,_=reports(interleaved.stderr,[f"probe ({triples[0]})",f"probe ({triples[1]})",f"probe2 ({triples[0]})"])
    assert not interleaved.stdout and all(export.resolve() in path.resolve().parents for _,path,_ in mixed),interleaved
    for triple, machine in zip(triples, (b"\x3e\x00", b"\xb7\x00")):
        assert actual[triple].startswith(b"\x7fELF\x02") and actual[triple][18:20] == machine
    # Hook stdout belongs to build diagnostics, not the launched application.
    (src / "hook.c").write_text('#include <stdio.h>\nint main(void){puts("build-hook-sentinel");return 0;}\n', encoding="utf-8")
    manifest = root / "Vyx.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + '\n[scripts.progress_hook]\nsources=["src/hook.c"]\n[hooks]\npre-build=["progress_hook"]\n', encoding="utf-8")
    hook_run = cli("run", "--target", "app", "-j2")
    assert hook_run.stdout.strip() == "43" and "build-hook-sentinel" in hook_run.stderr, hook_run
    reports(hook_run.stderr,["app"])
    # An independent project exercises the actual public SDK package, without
    # changing the target graph/cache of the incremental build fixture above.
    clock_project=root/"clock-package";clock_project.mkdir()
    (clock_project/"Vyx.toml").write_text('[project]\nname="clock"\ndefault="app"\n[dependencies]\ntime="std:time"\n[targets.app]\nkind="exe"\nsources=["main.vyx"]\ndeps=["time"]\n',encoding="utf-8")
    (clock_project/"main.vyx").write_text('module clock; use std.time; fn main()->i32 { let started=monotonic_nanos(); var elapsed=elapsed_nanos(started); while(elapsed<1000000u64){elapsed=elapsed_nanos(started);} let ended=monotonic_nanos(); if(ended<started||elapsed<1000000u64){return 1;} print("std.time PASS\\n");return 0;}\n',encoding="utf-8")
    clock=subprocess.run([str(compiler),"run","--manifest",str(clock_project/"Vyx.toml"),"-j1"],cwd=clock_project,env=env,capture_output=True,text=True,timeout=120)
    assert clock.returncode==0 and clock.stdout.strip()=="std.time PASS",clock;sequence(rows(clock.stderr))
    verify_include_search(compiler,root,env)
    print("Native project progress: parallel cold/warm actual timed Cache/Compile, colors, std.time, local rebuild, errors, quiet/verbose, stdout, metadata, receipt, independent ordered Target durations, ABI interleaving/export and hook stream isolation PASS")


if __name__ == "__main__":
    p = argparse.ArgumentParser();p.add_argument("--compiler", type=Path, required=True);p.add_argument("--clang",type=Path)
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-progress-") as tmp:
        verify(a.compiler.resolve(), Path(tmp), a.clang.resolve() if a.clang else None)
