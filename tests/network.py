"""Integration checks for the native network SDK using loopback only."""
import argparse
from pathlib import Path
import tempfile

from services import build, check


def test(compiler, root):
    check(build(compiler, root, "network", ["network", "collections", "tasks"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-network-") as scratch:
        test(args.compiler.resolve(strict=True), Path(scratch))
