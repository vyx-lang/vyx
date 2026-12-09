"""Exercise the public native package commands with Python unavailable to vyxc."""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import tempfile


def verify(compiler, root):
    env = dict(os.environ, VYX_PYTHON=str(root / "no-python"), VYX_CMAKE=str(root / "no-cmake"),
               VYX_REGISTRY=str(root / "registry"))

    def run(args, folder, ok=True):
        process = subprocess.run(args, cwd=folder, env=env, capture_output=True, text=True)
        if (process.returncode == 0) != ok:
            raise AssertionError(f"{args} in {folder}: {process.stdout}\n{process.stderr}")
        return process.stdout if ok else process.stderr

    def manifest(folder, name, version, dependencies=""):
        folder.mkdir(exist_ok=True)
        (folder / "Vyx.toml").write_text(
            f'[project]\nname="{name}"\nversion="{version}"\n'
            '[targets.lib]\nkind="static"\nsources=["lib.vyx"]\n'
            + dependencies,
            encoding="utf8",
        )

    def publish(name, version, dependencies="", ok=True):
        folder = root / name
        manifest(folder, name, version, dependencies)
        (folder / "lib.vyx").write_text(f"module {name};\n", encoding="utf8")
        run(["git", "init", "-q"], folder)
        run(["git", "add", "Vyx.toml", "lib.vyx"], folder)
        run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
             "-c", "commit.gpgsign=false", "commit", "-qm", "release"], folder)
        return run([compiler, "publish"], folder, ok=ok)

    def graph(*flags):
        report = json.loads(run([compiler, "resolve", "--graph", *flags], root))
        return {p["name"]: p["version"] for p in report["packages"]}

    publish("common", "1.0.0")
    publish("common", "1.5.0-beta.1")
    publish("common", "2.0.0")
    remote = root / "remote"
    remote.mkdir()
    run(["git", "init", "--bare", "-q", str(remote / "common.git")], root)
    run([compiler, "publish", "--registry", remote.as_uri()], root / "common")
    manifest(root, "app", "1.0.0", f'[dependencies]\ncommon={{registry="{remote.as_uri()}",version="2.0.0"}}')
    assert graph()["common"] == "2.0.0"
    publish("suite", "1.1.0", '[dependencies]\ncommon="^1.0.0"')
    publish("suite", "1.2.0", '[dependencies]\ncommon="^2.0.0"')
    manifest(root, "app", "1.0.0", '[dependencies]\nbase={package="common",version="^1.0.0"}\nsuite="~1.1.0"')
    assert graph() == {"app": "1.0.0", "common": "1.0.0", "suite": "1.1.0"}
    manifest(root, "app", "1.0.0", '[dependencies]\nbase={package="common",version="^1.0.0"}\nsuite=">=1.1.0 <2.0.0"')
    # suite 1.2 is explored first. Its common 2 dependency conflicts with base.
    assert graph("--update")["suite"] == "1.1.0"
    publish("common", "1.4.0")
    assert graph()["common"] == "1.0.0"
    assert graph("--update")["common"] == "1.4.0"
    publish("common", "1.4.0", '[dependencies]\nextra="*"', ok=False)

    lock = (root / "Vyx.lock").read_bytes()
    (root / "registry").rename(root / "offline")
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        assert all(c["common"] == "1.4.0" for c in pool.map(lambda _: graph("--locked"), range(3)))
    assert (root / "Vyx.lock").read_bytes() == lock
    (root / "offline").rename(root / "registry")
    manifest(root, "app", "1.0.0", '[dependencies]\ncommon="=1.5.0-beta.1"')
    assert graph("--update")["common"] == "1.5.0-beta.1"
    manifest(root, "app", "1.0.0", '[dependencies]\ncommon="^9.0.0"')
    before = (root / "Vyx.lock").read_bytes()
    assert "satisfies" in run([compiler, "resolve"], root, ok=False)
    assert (root / "Vyx.lock").read_bytes() == before
    manifest(root, "app", "1.0.0", '[dependencies]\ncommon={vesrion="1.0.0"}')
    assert "vesrion" in run([compiler, "metadata"], root, ok=False)
    manifest(root, "app", "1.0.0", '[hooks]\nwrong-phase=["missing.vyx"]')
    assert "wrong-phase" in run([compiler, "metadata"], root, ok=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx native registry ") as tmp:
        verify(args.compiler.resolve(), Path(tmp))
