"""Build one freestanding Vyx module for each supported CPU target."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def check_header(data, fmt, machine):
    if fmt == "elf":
        assert data[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<HH", data, 16) == (1, machine)
    elif fmt == "macho":
        assert struct.unpack_from("<II", data) == (0xfeedfacf, machine)
        assert struct.unpack_from("<I", data, 12)[0] == 1
    else:
        assert struct.unpack_from("<H", data)[0] == machine


def main(compiler):
    with tempfile.TemporaryDirectory(prefix="vyx cpu targets ") as tmp:
        root = Path(tmp)
        (root / "api.vyx").write_text("module api; pub fn pointer_bytes()->usize{return sizeof::<rawptr>();}")
        (root / "native.c").write_text("int native_value(void) { return 42; }")
        (root / "Vyx.toml").write_text('''[project]
name="cpu"
[targets.api]
kind="object"
sources=["api.vyx"]
[targets.native]
kind="static"
sources=["native.c"]
''')
        targets = (
            ("x86_64-pc-windows-msvc", "coff", 0x8664),
            ("x86_64-unknown-linux-gnu", "elf", 62),
            ("aarch64-unknown-linux-gnu", "elf", 183),
            ("x86_64-apple-darwin", "macho", 0x01000007),
            ("arm64-apple-darwin", "macho", 0x0100000c),
            ("aarch64-linux-android24", "elf", 183),
        )
        receipt = root / "artifact"
        for triple, fmt, machine in targets:
            subprocess.run([compiler, "build", "--target", "api", "--triplet", triple,
                            "--artifact-file", receipt], cwd=root, check=True)
            artifact = Path(receipt.read_text().strip())
            check_header(artifact.read_bytes(), fmt, machine)
            # Exercise archiving without target startup objects, libc, or a linker.
            # The native library and the Vyx object must use the same machine ABI.
            subprocess.run([compiler, "build", "--target", "native", "--triplet", triple,
                            "--artifact-file", receipt], cwd=root, check=True)
            archive = Path(receipt.read_text().strip()).read_bytes()
            assert archive[:8] == b"!<arch>\n"
            offset = 8
            while offset < len(archive):
                header = archive[offset:offset + 60]
                size = int(header[48:58])
                payload = archive[offset + 60:offset + 60 + size]
                # BSD ar places extended member names at the start of the payload.
                if header.startswith(b"#1/"):
                    payload = payload[int(header[3:16]):]
                if (payload.startswith((b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\x64\x86"))):
                    check_header(payload, fmt, machine)
                    break
                offset += 60 + size + size % 2
            else:
                raise AssertionError(f"Missing target object in {triple} archive")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(strict=True))
