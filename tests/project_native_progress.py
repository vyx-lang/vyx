"""Native project progress: real completion, cache, errors and stdout contracts."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

PROGRESS = re.compile(r"^\[(\d+)/(\d+)\] (.+)$", re.MULTILINE)


def rows(stderr):
    return [(int(n), int(total), label) for n, total, label in PROGRESS.findall(stderr)]


def sequence(lines, *, complete=True):
    assert lines, lines
    totals = {total for _, total, _ in lines}
    assert len(totals) == 1, lines
    assert all(0 <= n <= total for n, total, _ in lines), lines
    assert [n for n, _, _ in lines] == sorted({n for n, _, _ in lines}), lines
    if complete:
        assert lines[-1][0] == lines[-1][1], lines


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
    (src / "helper.c").write_text('int native_value(void){return 40;}\n', encoding="utf-8")
    (src / "main.vyx").write_text('module app; use left; use right; fn main()->i32 { print("${answer()+other()}\\n"); return 0; }\n', encoding="utf-8")
    (src / "probe.vyx").write_text('module probe; pub fn size()->usize{return sizeof::<usize>();}\n', encoding="utf-8")
    (src / "smoke.vyx").write_text('module smoke; fn main()->i32{return 0;}\n', encoding="utf-8")
    poison = root / "do-not-launch-cmake"
    env = dict(os.environ, VYX_PROJECT_ENGINE="native", VYX_CMAKE=str(poison), VYX_NINJA=str(poison))
    if clang:
        env["VYX_CLANG"] = str(clang)

    def cli(*args, ok=True):
        result = subprocess.run([str(compiler), *map(str, args)], cwd=root, env=env,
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
    assert subprocess.run([product], capture_output=True, text=True).stdout.strip() == "42"

    stamp = product.stat().st_mtime_ns
    hot = cli("build", "-j4", "--artifact-file", receipt)
    cached = rows(hot.stderr);sequence(cached)
    assert len(cached) == 1 and cached[0][2] == "Up to date", hot.stderr
    assert product.stat().st_mtime_ns == stamp
    artifact_stdout(hot, product)

    left.write_text(left.read_text().replace("+1", "+2"), encoding="utf-8")
    changed = cli("build", "-j4")
    incremental = rows(changed.stderr);sequence(incremental)
    compiled = [label for _, _, label in incremental if label.startswith("Compile ")]
    assert any("left" in label for label in compiled) and not any("right" in label or "helper.c" in label for label in compiled), changed.stderr
    assert subprocess.run([product], capture_output=True, text=True).stdout.strip() == "43"
    run = cli("run", "-q", "-j4")
    assert run.stdout.strip() == "43" and not rows(run.stderr), run
    quiet = cli("build", "--quiet", "-j4")
    artifact_stdout(quiet, product)
    assert not rows(quiet.stderr), quiet
    verbose = cli("build", "-v", "-j4")
    assert "project backend=native" in (verbose.stdout+verbose.stderr) and "jobs executed 0" in (verbose.stdout+verbose.stderr), verbose
    artifact_stdout(verbose, product)
    verbose_run = cli("run", "--verbose", "-j2")
    assert verbose_run.stdout.strip() == "43" and "project backend=native" in verbose_run.stderr, verbose_run
    quiet_cold = cli("build", "-q", "--build-dir", root / "quiet-state", "-j2")
    cold_path = Path(quiet_cold.stdout.strip())
    assert cold_path.is_absolute() and cold_path.is_file() and cold_path.resolve() != product.resolve(), quiet_cold
    artifact_stdout(quiet_cold, cold_path)
    assert not rows(quiet_cold.stderr), quiet_cold
    for command in ("build", "run", "test", "check"):
        help_text = cli(command,"--help").stdout
        assert "--verbose" in help_text and "--quiet" in help_text, help_text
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
    assert not failed.stdout.strip(), failed.stdout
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
    assert not broken_link.stdout.strip(), broken_link.stdout
    helper.write_text(old_helper,encoding="utf-8")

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
    for triple, machine in zip(triples, (b"\x3e\x00", b"\xb7\x00")):
        assert actual[triple].startswith(b"\x7fELF\x02") and actual[triple][18:20] == machine
    # Hook stdout belongs to build diagnostics, not the launched application.
    (src / "hook.c").write_text('#include <stdio.h>\nint main(void){puts("build-hook-sentinel");return 0;}\n', encoding="utf-8")
    manifest = root / "Vyx.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + '\n[scripts.progress_hook]\nsources=["src/hook.c"]\n[hooks]\npre-build=["progress_hook"]\n', encoding="utf-8")
    hook_run = cli("run", "--target", "app", "-j2")
    assert hook_run.stdout.strip() == "43" and "build-hook-sentinel" in hook_run.stderr, hook_run
    print("Native project progress: parallel cold/warm, local rebuild, errors, quiet/verbose, stdout, metadata, receipt, two real ABI artifacts and hook stream isolation PASS")


if __name__ == "__main__":
    p = argparse.ArgumentParser();p.add_argument("--compiler", type=Path, required=True);p.add_argument("--clang",type=Path)
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-progress-") as tmp:
        verify(a.compiler.resolve(), Path(tmp), a.clang.resolve() if a.clang else None)
