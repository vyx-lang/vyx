"""Link device bitcode, mark requested GPU entry points and lower one module to PTX."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def bitcode_inputs(ar, paths, temp):
    for path in paths:
        with open(path, "rb") as binary:
            signature = binary.read(8)
        if signature not in (b"!<arch>\n", b"!<thin>\n"):
            yield path
            continue
        members = subprocess.check_output([ar, "t", path], text=True).splitlines()
        if len(set(members)) != len(members):
            raise ValueError(f"NVPTX bitcode archive contains duplicate member names: {path}")
        for member in members:
            with tempfile.NamedTemporaryFile(dir=temp, suffix=".bc", delete=False) as extracted:
                subprocess.run([ar, "p", path, member], stdout=extracted, check=True)
            yield extracted.name


def emit(clang, ar, flags, kernels, options, output, objects):
    args = [clang, *flags, "-Wno-override-module", "-S", "-emit-llvm", "-x", "ir", "-"]
    with tempfile.TemporaryDirectory(prefix="vyx-ptx-") as temp:
        for obj in bitcode_inputs(ar, objects, temp):
            args.extend(["-Xclang", "-mlink-bitcode-file", "-Xclang", obj])
        linked = subprocess.check_output([*args, "-o", "-"], input="; device module\n", text=True)
    for symbol in kernels:
        pattern = rf"^(define [^\n@]*?)void (@{re.escape(symbol)}\()"
        linked, count = re.subn(pattern, r"\1ptx_kernel void \2", linked, flags=re.M)
        if count != 1:
            raise ValueError(f"kernel {symbol!r} requires a defined void function with that ABI symbol")
    subprocess.run([clang, *flags, *options, "-Wno-override-module", "-S", "-x", "ir",
                    "-", "-o", output], input=linked, text=True, check=True)


if __name__ == "__main__":
    compiler, ar, flags, kernels, options, out, *objects = sys.argv[1:]
    try:
        emit(compiler, ar, json.loads(flags), json.loads(kernels), json.loads(options), Path(out), objects)
    except (ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
