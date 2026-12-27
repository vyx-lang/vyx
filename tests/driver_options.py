"""Exercise the installed driver's own option schema and check observable results."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def verify(compiler, root):
    def run(*args, fail=False):
        p = subprocess.run([compiler, *args], cwd=root, capture_output=True, text=True, timeout=60)
        assert p.returncode == int(fail), (args, p.returncode, p.stdout, p.stderr)
        return p.stderr if fail else p.stdout

    def check(*args):
        return json.loads(run(*args))

    commands = check("help", "--json")["commands"]
    assert len({c["name"] for c in commands}) == len(commands)
    manual = run("man").replace(r"\-", "-")
    assert manual.startswith(".TH VYXC 1")
    shells = next(c["modes"] for c in commands if c["name"] == "completion")
    scripts = {}
    for shell in shells:
        data = subprocess.check_output([compiler, "completion", shell], cwd=root)
        assert b"\r" not in data, shell
        scripts[shell] = data.decode()
    count = 0
    for cmd in commands:
        name = cmd["name"]
        prefix = [name] if name else []
        help_text = run(*prefix, "--help")
        assert cmd["usage"] == help_text.splitlines()[0], name
        assert run("help", *prefix) == help_text
        assert cmd["usage"] in manual
        assert cmd["passthrough"] == (name in ("run", "jit", "test", "dap"))
        assert cmd["maxOperands"] is None or cmd["minOperands"] <= cmd["maxOperands"]
        seen = set()
        for opt in cmd["options"]:
            count += 1
            long = opt["name"]
            key = long[2:]
            for spelling in filter(None, (long, opt["short"])):
                assert spelling not in seen, (name, spelling)
                seen.add(spelling)
                assert spelling in help_text and spelling in manual, (name, spelling)
                for shell, script in scripts.items():
                    assert spelling in script, (shell, name, spelling)
            argv = opt["example"]
            parsed = check(*argv)
            assert parsed["command"] == name and parsed["tail"] == [], parsed
            value = parsed["options"][key]
            if opt["type"] == "bool":
                assert value is True
            elif opt["type"] in ("level", "count"):
                assert type(value) is int and value == int(argv[-1])
            elif opt["repeat"] == "append":
                assert value == argv[-1:]
            else:
                assert value == argv[-1]
            alternate = argv.copy()
            position = alternate.index(long)
            if opt["short"]:
                alternate[position] = opt["short"]
                if opt["type"] != "bool":
                    alternate[position] += alternate.pop()
                assert check(*alternate) == parsed, alternate
            if opt["type"] != "bool":
                assert check(*argv[:-2], long + "=" + argv[-1]) == parsed
            for choice in opt["choices"]:
                assert choice in help_text and choice in manual
                assert check(*argv[:-1], choice)["options"][key] == choice
        for first, second in cmd["conflicts"]:
            assert first in seen and second in seen
            options = {o["name"]: o for o in cmd["options"]}
            extra = options[second]["example"]
            assert run(*options[first]["example"], *extra[extra.index(second):], fail=True)
    assert not list(root.iterdir()), "schema examples must never write files or invoke the backend"
    print(f"Checked {count} option entries across {len(commands)} commands", flush=True)

    flags = check("link", "--check-args", "-xrLdir", "-L", "lib", "-lfoo", "-l", "bar",
                  "main.o", "--link-arg", "--no-entry", "--kind=wasm", "-oapp")["options"]
    assert flags["cxx"] and flags["with-runtime"]
    assert flags["library-path"] == ["dir", "lib"] and flags["library"] == ["foo", "bar"]
    assert flags["link-arg"] == ["--no-entry"]
    opts = check("build", "--check-args", "-kj4", "-O0", "--opt-level=1", "-O2",
                 "--jobs", "3", "--target=first", "--target", "second")["options"]
    assert opts["opt-level"] == 2 and opts["jobs"] == 3 and opts["locked"] is True
    assert opts["target"] == ["first", "second"]
    operands = ["-3", "-1.25", "-.5", "-42e-3", "-", "--", "-h", "--emit=x", ""]
    assert check("--check-args", *operands)["operands"] == operands[:5] + operands[6:]
    tail = ["", "a;b", "a b", "-2", "-h", "--help", "--", "--color="]
    for prefix in (["run"], ["jit", "source.vyx"]):
        assert check(*prefix, "--check-args", "--", *tail)["tail"] == tail
    forward = check("link", "--check-args", "--driver-command", "clang", *tail)
    assert forward["tail"] == tail
    assert json.loads(run("link", "--driver-command", sys.executable, "-c",
                          "import sys,json; print(json.dumps(sys.argv[1:]))", *tail)) == tail
    for argv, message in [
        (["-o"], "missing value"), (["-o", "--"], "missing value"), (["--output="], "empty value"),
        (["-oone", "--output", "two"], "duplicate option"),
        (["build", "--locked=false"], "takes no value"),
        (["run", "-j0"], "positive"), (["build", "--jobs=-2"], "positive"),
        (["build", "-j2147483648"], "positive"), (["-O4"], "optimization level"),
        (["opt", "in.ll", "-oout", "--passes=p", "-O2"], "choose"),
        (["metadata", "--locked", "--update"], "mutually exclusive"),
        (["link", "--kind=invalid"], "expects"), (["link", "-oout", "--bad"], "unknown option"),
        (["build", "--passes=x"], "unknown option"), (["jit", "main.vyx", "-oout"], "unknown option"),
        (["web", "unknown", "main.vyx", "-oout"], "expected"),
        (["opt", "main.ll"], "missing required"), (["version", "extra"], "takes no arguments"),
        (["help", "bogus"], "unknown command"),
    ]:
        assert message in run(*argv, fail=True), argv

    # Go past parser validation with a real object and archive, a reordered
    # --kind, and a source whose name would otherwise look like an option.
    (root / "-source.vyx").write_text("fn main()->i32 { return 42; }")
    run("-cO2", "--output=main.o", "--", "-source.vyx")
    run("link", "main.o", "-oout.a", "--kind=static")
    assert (root / "out.a").read_bytes().startswith(b"!<arch>")
    run("--emit", "llvm", "-oir.ll", "--", "-source.vyx")
    run("opt", "ir.ll", "--emit", "bc", "-O", "1", "--output=ir.bc")
    assert (root / "ir.bc").read_bytes().startswith(b"BC")
    for shell in ("bash", "zsh", "fish"):
        executable = shutil.which(shell)
        if executable:
            subprocess.run([executable, "-n"], input=scripts[shell].encode(), check=True, cwd=root)
    if shutil.which("groff"):
        subprocess.run(["groff", "-man", "-Tutf8"], input=run("man"), text=True,
                       check=True, stdout=subprocess.DEVNULL, cwd=root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix="vyxc driver ") as folder:
        verify(parser.parse_args().compiler.resolve(), Path(folder))
