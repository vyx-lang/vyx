"""Exercise the public std:args API as a separately built SDK client."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def check_completions(run, root):
    for shell in ("bash", "fish", "zsh", "powershell"):
        script = run("completion", shell)
        assert "color-tool" in script and "vyxc" not in script
        assert "--mode" in script and "rgb gray" in script and "--output" in script
        # Invoke the generated code where a shell is installed. Bash and Zsh
        # receive the same word arrays they use for interactive completion.
        if shell == "powershell":
            tool = shutil.which("pwsh") or shutil.which("powershell")
            if not tool:
                continue
            code = script + """
$line = 'color-tool paint --mode gr'
(TabExpansion2 $line $line.Length).CompletionMatches.CompletionText
$line = 'color-tool paint --qui'
(TabExpansion2 $line $line.Length).CompletionMatches.CompletionText
"""
            command = [tool, "-NoProfile", "-NonInteractive", "-Command", code]
        else:
            tool = shutil.which(shell)
            if not tool or os.name == "nt":
                continue
            if shell == "bash":
                code = script + r"""
enable -n mapfile 2>/dev/null || :
COMP_WORDS=(color-tool paint --mode gr); COMP_CWORD=3; _color_tool
printf '%s\n' "${COMPREPLY[@]}"
COMP_WORDS=(color-tool paint --qui); COMP_CWORD=2; _color_tool
printf '%s\n' "${COMPREPLY[@]}"
COMP_WORDS=(color-tool paint -- --qui); COMP_CWORD=3; _color_tool
test "${#COMPREPLY[@]}" -eq 0
"""
            elif shell == "fish":
                code = script + """
complete -C 'color-tool paint --mode gr'
complete -C 'color-tool paint --qui'
complete -C 'color-tool paint -- --qui'
"""
            else:
                code = """
compdef() { :; }
compadd() { shift; for item in "$@"; do [[ "$item" = "$words[CURRENT]"* ]] && print -r -- "$item"; done; return 0; }
""" + script + """
words=(color-tool paint --mode gr); CURRENT=4; _color_tool
words=(color-tool paint --qui); CURRENT=3; _color_tool
"""
            command = [tool, "-c", code]
        actual = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=30)
        assert actual.returncode == 0 and actual.stdout.splitlines() == ["gray", "--quiet"], (shell, actual)
        print(f"Checked {shell} candidates", flush=True)


def verify(compiler, root):
    shutil.copyfile(Path(__file__).with_suffix(".vyx"), root / "palette.vyx")
    (root / "Vyx.toml").write_text("""
[project]
name = "palette"
default = "palette"

[dependencies]
args = "std:args"
collections = "std:collections"

[targets.palette]
sources = ["palette.vyx"]
deps = ["args", "collections"]
""", encoding="utf-8")
    receipt = root / "product.txt"
    subprocess.run([compiler, "build", "--artifact-file", receipt], cwd=root, check=True, timeout=180)
    program = Path(receipt.read_text(encoding="utf-8").strip())

    def run(*args, status=0):
        p = subprocess.run([program, *args], cwd=root, capture_output=True, encoding="utf-8", timeout=15)
        assert p.returncode == status, (args, p)
        return p.stdout

    run()
    schema = json.loads(run("--schema"))
    assert schema["program"] == "color-tool"
    root_cmd, completion, paint = schema["commands"]
    assert root_cmd["summary"] == 'Paint "色彩".\nOne line per color.'
    assert completion["name"] == "completion" and paint["name"] == "paint"
    assert paint["conflicts"] == [["--quiet", "--verbose"]]
    assert [opt["name"] for opt in paint["options"] if opt["standalone"]] == ["--help"]
    assert paint["usage"] == run("paint", "-h").splitlines()[0]
    assert paint["usage"] in run("--manual").replace(r"\-", "-")
    assert "rgb, gray" in run("paint", "--help")
    tail = ["", "--mode=rgb", "one;two", "空 格", "--"]
    actual = json.loads(run("paint", "-qn-5", "-I路径", "--include=second", "--offset", "-2147483648",
                            "-mgray", "-oout", "image.png", "--", *tail))
    assert actual == {"command": "paint", "operands": ["image.png"], "options": {
        "quiet": True, "include": ["路径", "second"], "offset": -2147483648,
        "mode": "gray", "output": "out"}, "tail": tail}, actual
    repeated = json.loads(run("paint", "file", "-vvl-2", "--layer=+3", "-oout"))["options"]
    assert repeated["verbose"] == [True, True] and repeated["layer"] == [-2, 3], repeated
    assert all(type(item) is bool for item in repeated["verbose"])
    for args, message in [
        (["-oout", "-qv"], "incompatible verbosity"),
        (["-oout", "-n-2147483649"], "expects an integer"),
        (["-oout", "--offset=2147483648"], "expects an integer"),
        (["-oout", "--layer=11"], "expects an integer"),
        (["-oout", "-oagain"], "duplicate option"),
        (["-oout", "-munknown"], "expects rgb, gray"),
        (["-oout", "-界"], "unknown option"),
        (["-oout", "--quiet=true"], "takes no value"),
        (["--output="], "empty value"),
        (["-o"], "missing value"),
        ([], "missing required"),
    ]:
        assert message in run("paint", "file", *args, status=2), args
    assert "unsupported" in run("completion", "other", status=2)
    check_completions(run, root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix="vyx cli ") as tmp:
        verify(parser.parse_args().compiler.resolve(strict=True), Path(tmp))
