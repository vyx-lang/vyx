"""Cold-build the compiler twice through its own TOML project and compare the products."""
import argparse
import filecmp
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def build(compiler, project, generation, env):
    generation.mkdir()
    receipt = generation / "artifact.txt"
    subprocess.run([compiler, "build", "-j2", "--build-dir", generation, "--artifact-file", receipt],
                   env=env, cwd=project, check=True)
    product = Path(receipt.read_text(encoding="utf-8").strip()).resolve(strict=True)
    if not product.is_relative_to(generation):
        raise RuntimeError(f"compiler was built outside the requested directory: {product}")
    return product


def module_outputs(generation):
    (module_dir,) = generation.glob("*/*/work/vyx/modules")
    files = {}
    for extension in (".vyi", ".o"):
        outputs = list(module_dir.rglob("*" + extension))
        if not outputs:
            raise RuntimeError(f"missing {extension} outputs in {generation}")
        files.update((p.relative_to(module_dir), p) for p in outputs)
    return files


def verify(seed, temp, env):
    root = Path(__file__).resolve().parents[1]
    stage1 = temp / "stage1"
    stage2 = temp / "stage2"
    first = build(seed, root / "compiler", stage1, env)
    second = build(first, root / "compiler", stage2, env)
    identities = [subprocess.check_output([cc, "version"], cwd=temp, env=env).splitlines()
                  for cc in (seed, first, second)]
    if identities[0][:4] != identities[1][:4] or identities[1] != identities[2]:
        raise RuntimeError(f"project compiler identity mismatch: {identities}")
    before, after = module_outputs(stage1), module_outputs(stage2)
    if before.keys() != after.keys():
        raise RuntimeError(f"module output sets differ: {before.keys() ^ after.keys()}")
    for key in before:
        if not filecmp.cmp(before[key], after[key], shallow=False):
            raise RuntimeError(f"module output differs between generations: {key}")
    if not filecmp.cmp(first, second, shallow=False):
        raise RuntimeError("linked compiler differs between generations")
    probe = temp / ("native" + second.suffix)
    subprocess.run([second, root / "tests/native.vyx", "--emit=exe", "-o", probe], env=env, check=True)
    result = subprocess.run([probe], stdout=subprocess.PIPE)
    if (result.returncode, result.stdout) != (42, b"AB"):
        raise RuntimeError(f"native probe returned {result.returncode}, stdout={result.stdout!r}")
    print(f"Project fixed point: {len(before)} module outputs and the compiler are byte-identical")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("compiler", "cmake", "ninja"):
        parser.add_argument("--" + option, required=True)
    args = parser.parse_args()
    # Debug PE images embed the absolute path to their PDB. Compare release
    # compiler binaries so the generation directory is not part of the image.
    # Installed compiler project bootstrap must not invoke either build
    # program; deliberately poison both paths. The version hook itself is
    # native Vyx, and no Python dependency is needed for this graph.
    invalid = Path(tempfile.gettempdir()) / "vyx-unavailable-native-project-tool"
    env = dict(os.environ, VYX_PROJECT_ENGINE="native", VYX_CMAKE=str(invalid / "cmake"),
               VYX_NINJA=str(invalid / "ninja"), VYX_PYTHON=str(invalid / "python"))
    with tempfile.TemporaryDirectory(prefix="vyx-bootstrap-") as workspace:
        verify(Path(args.compiler).resolve(strict=True), Path(workspace), env)
