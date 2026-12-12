"""Build isolated SDK clients, and exercise real database and network backends."""
import argparse
import ctypes.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile

TESTS = Path(__file__).resolve().parent


def build(compiler, root, name, packages):
    project = root / name
    project.mkdir()
    (project / "main.vyx").write_bytes((TESTS / f"stdlib_{name}.vyx").read_bytes())
    deps = "\n".join(f'{p} = "std:{p}"' for p in packages)
    names = ", ".join(f'"{p}"' for p in packages)
    (project / "Vyx.toml").write_text(
        f'[project]\nname = "test_{name}"\ndefault = "app"\n'
        f'[dependencies]\n{deps}\n[targets.app]\nsources = ["main.vyx"]\ndeps = [{names}]\n',
        encoding="utf-8")
    env = dict(os.environ, VYX_STDLIB=str(TESTS.parent / "stdlib"))
    receipt = project / "app.txt"
    subprocess.run([compiler, "build", "--artifact-file", receipt], env=env, cwd=project,
                   timeout=150, check=True)
    return Path(receipt.read_text(encoding="utf-8").strip())


def check(app, *args):
    child = subprocess.run([app, *args], cwd=app.parent, timeout=30)
    if child.returncode != 42:
        raise RuntimeError(f"{app} exited with {child.returncode}")


def sqlite_library(root):
    if sys.platform == "linux" and not ctypes.util.find_library("sqlite3"):
        raise RuntimeError("SQLite SDK tests require libsqlite3")
    if sys.platform == "linux" and os.environ.get("VYX_SQLITE_LIBRARY", "").endswith(".so.0"):
        (root / "libsqlite3.so").symlink_to(os.environ["VYX_SQLITE_LIBRARY"])
        os.environ["LIBRARY_PATH"] = os.pathsep.join([str(root), os.environ.get("LIBRARY_PATH", "")])


def database(compiler, root):
    sqlite_library(root)
    app = build(compiler, root, "sqlite", ["sqlite", "collections"])
    check(app)
    check(build(compiler, root, "orm", ["orm", "sqlite", "collections", "serde"]))
    source = root / "escape.vyx"
    source.write_text("module invalid; use std.sqlite;\n"
                      "fn bad() -> Result<Statement<'static>,SqlError> { "
                      'let db = Database::memory()?; return db.prepare("SELECT 1"); }\n', encoding="utf-8")
    interface = next((root / "sqlite").glob(".vyx/build/*/*/work/vyx/modules/interfaces/std/sqlite.vyi"))
    result = subprocess.run([compiler, source, "--interface-root", interface.parents[1], "--emit=mir"],
                            capture_output=True, cwd=root, timeout=20)
    assert result.returncode != 0 and b"borrow outlives" in result.stderr, result.stderr


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-services-") as scratch:
        database(args.compiler.resolve(strict=True), Path(scratch))
