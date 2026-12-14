"""Build Markdown examples with the checked-out SDK, without rewriting the Vyx snippets."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def blocks(doc, language):
    text = (ROOT / doc).read_text(encoding="utf-8")
    return re.findall(r"^```" + language + r"\n(.*?)^```", text, re.M | re.S)


def run(cwd, *args, status=0):
    p = subprocess.run(args, cwd=cwd, capture_output=True, timeout=180,
                       encoding="utf-8", errors="replace")
    if p.returncode != status:
        raise RuntimeError(f"{args} exited {p.returncode}\n{p.stdout}\n{p.stderr}")
    return p.stdout


def check_guides(compiler, root):
    commands = json.loads(run(root, compiler, "help", "--json"))["commands"]
    available = {cmd["name"] for cmd in commands} - {""}
    design = (ROOT / "设计文档.md").read_text(encoding="utf-8").split("## 命令行与开发工具")[1]
    listed = set(re.findall(r"`vyxc ([a-z][a-z-]*)\b", design.split("### 后续规划")[0]))
    assert listed == available, ("driver command list is stale", listed ^ available)
    compiler_options = next(cmd["options"] for cmd in commands if not cmd["name"])
    formats = next(set(opt["choices"]) for opt in compiler_options if opt["name"] == "--emit")
    guide = (ROOT / "docs/projects.md").read_text(encoding="utf-8")
    table = guide.split("| `--emit` 的取值 |", 1)[1].split("\n\n", 1)[0]
    documented = set(re.findall(r"`([a-z][a-z-]*)`", table))
    assert formats == documented, ("output formats are stale", formats ^ documented)
    print(f"Checked {len(available)} commands and {len(formats)} output formats.", flush=True)

    for name, source in zip(("provider", "api", "main"), blocks("DCI.md", "vyx")):
        (root / f"{name}.vyx").write_text(source, encoding="utf-8")
    run(root, compiler, "provider.vyx", "--emit=dcib", "-o", "arithmetic.dcib")
    run(root, compiler, "provider.vyx", "--emit=obj", "-o", "arithmetic.o")
    run(root, compiler, "api.vyx", "--emit=vyi", "-o", "math_api.vyi")
    run(root, compiler, "main.vyx", "--interface", "math_api.vyi", "--link-obj", "arithmetic.o",
        "--emit=exe", "-o", "dci.exe")
    (root / "arithmetic.dcib").rename(root / "offline.dcib")
    run(root, root / "dci.exe", status=42)
    print("DCI.md offline client OK", flush=True)

    names = ("model", "client", "geometry", "legacy", "score", "compat", "check")
    for name, source in zip(names, blocks("Effect.md", "vyx")):
        (root / f"{name}.vyx").write_text(source, encoding="utf-8")
    (root / "policy.attr").write_text(blocks("Effect.md", "text")[0], encoding="utf-8")
    run(root, compiler, "model.vyx", "--attr", "policy.attr", "--emit=vyi", "-o", "model.vyi")
    attrs = ("--attr", "policy.attr", "--emit=effects")
    direct = run(root, compiler, "client.vyx", "--module-source", "model.vyx", *attrs)
    imported = run(root, compiler, "client.vyx", "--interface", "model.vyi", *attrs)
    assert direct == imported and "VYX-EFFECT-FACTS" in direct
    for name, options in (("client", ["--interface", "model.vyi", "--attr", "policy.attr"]),
                          ("legacy", ["--module-source", "geometry.vyx"]), ("score", []),
                          ("check", ["--module-source", "compat.vyx"])):
        run(root, compiler, name + ".vyx", *options, "--emit=exe", "-o", name + ".exe")
        run(root, root / (name + ".exe"), status=42)
        print(f"Effect.md {name} OK", flush=True)


def verify(compiler, root):
    check_guides(compiler, root)
    run(root, compiler, "new", "hello")
    hello = root / "hello"
    main = hello / "src/main.vyx"
    main.write_text(blocks("README.md", "vyx")[0], encoding="utf-8")
    output = run(hello, compiler, "run", "-j2")
    assert "你 · Vyx" in output, output
    for kind in ("ast", "mir", "mlir"):
        run(hello, compiler, main, "--emit=" + kind, "-o", kind)
        assert (hello / kind).stat().st_size
    print("README.md OK", flush=True)

    # Only run self-contained examples here. Native libraries and GPU examples
    # need the corresponding integration suites and their platform fixtures.
    packages = ["algorithm", "args", "collections", "delegate", "format", "io",
                "math", "miniz", "regex", "serde", "stb_image", "std", "sync", "tasks", "testing"]
    if os.name == "nt":
        packages.append("win32")
    for name in ["projects", *packages]:
        doc = "docs/projects.md" if name == "projects" else f"stdlib/{name}/README.md"
        examples = blocks(doc, "vyx")
        # The second math example requires OpenBLAS, GSL and SLEEF.
        if name not in ("testing", "std"):
            examples = examples[:1]
        assert examples, doc
        for index, source in enumerate(examples):
            project = root / f"{name}-{index}"
            project.mkdir()
            path = "main.vyx"
            if name in ("projects", "args", "miniz"):
                manifest = blocks(doc, "toml")[0]
                if name == "projects":
                    path = "src/main.vyx"
                    (project / "src").mkdir()
            else:
                deps = [name]
                if "use std.collections;" in source and name != "collections":
                    deps.append("collections")
                manifest = '[project]\nname = "app"\n[dependencies]\n'
                manifest += "".join(f'{d} = "std:{d}"\n' for d in deps)
                manifest += '[targets.app]\nsources = ["main.vyx"]\ndeps = ' + json.dumps(deps)
            (project / path).write_text(source, encoding="utf-8")
            (project / "Vyx.toml").write_text(manifest, encoding="utf-8")
            run(project, compiler, "build", "-j2", "--artifact-file", "product.txt")
            exe = Path((project / "product.txt").read_text(encoding="utf-8").strip())
            args = ["-n-2", "--mode=gray", "-o", "b.png", "a.png"] if name == "args" else []
            status = 42 if name == "win32" or (name == "std" and index == 0) else 0
            output = run(project, exe, *args, status=status)
            if name in ("projects", "delegate"):
                assert output.strip() == "42", output
            if name == "args":
                assert json.loads(output) == json.loads(blocks(doc, "json")[0]), output
            print(f"{doc} example {index + 1} OK", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix="vyx-docs-") as tmp:
        verify(parser.parse_args().compiler.resolve(), Path(tmp))
