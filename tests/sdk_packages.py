"""Test the installed-package path using this checkout's SDK and client sources."""
import argparse
import io
import json
import os
from pathlib import Path
import select
import subprocess
import zipfile
import zlib


TESTS = Path(__file__).resolve().parent
INVALID = {
    "miniz": [
        ('fn bad() -> Result<ZipReader<\'static>,MinizError> { let v = Vec<u8>::new(); '
         'return ZipReader::open(&v); }', "borrow outlives its owner"),
        ('fn bad() -> Result<usize,MinizError> { var v = Vec<u8>::new(); let r = ZipReader::open(&v)?; '
         'v.push(0); return Ok(r.len()); }', "borrow"),
        ('fn bad(w: ZipWriter) -> void { w.finish(); w.finish(); }', "moved"),
    ],
    "security": [
        ('fn bad(h: Hasher) -> void { h.finish(); h.finish(); }', "moved"),
        ('fn bad(k: Ed25519Key) -> void { let other = k; k.public_key(); }', "moved"),
    ],
    "win32": [
        ('fn bad() -> Result<Symbol<\'static,u32>,WinError> { let dll = Library::system("kernel32.dll")?; '
         'return dll.symbol::<u32>("GetCurrentProcessId"); }', "borrow outlives its owner"),
        ('fn bad(dll: Library) -> Result<u32,WinError> { let call = dll.symbol::<u32>("GetCurrentProcessId")?; '
         'let moved = dll; return Ok(call()); }', "owner is borrowed"),
        ('fn bad(event: WinEvent) -> void { let moved = event; event.signal(); }', "moved"),
        ('fn bad(dll: Library) -> Result<(),WinError> { let call = dll.symbol::<String>("Bad")?; '
         'return Ok(()); }', "unsupported C callback result"),
    ] if os.name == "nt" else [],
}


def verify_console(run, program):
    for mode in ("auto", "never", "force"):
        for no_color in ("", "1"):
            stdout, stderr = run(program, mode, status=42, NO_COLOR=no_color)
            expected = (b"out", b"err")
            if mode == "force":
                expected = tuple(b"\x1b[1;31m" + part + b"\x1b[0m" for part in expected)
            assert (stdout, stderr) == expected, (mode, no_color, stdout, stderr)
    stdout, stderr = run(program, "unicode", status=42)
    assert stdout.splitlines() == ["界🌱".encode()] and stderr.splitlines() == [b"line"]
    if os.name == "posix":
        # Detect stdout and stderr separately. Redirecting one must not
        # disable terminal color on the other.
        for term, no_color, colored in (("xterm", "", True), ("xterm", "1", False), ("dumb", "", False)):
            master, slave = os.openpty()
            try:
                _, error = run(program, "auto", status=42, out=slave, TERM=term, NO_COLOR=no_color)
                assert error == b"err" and select.select([master], [], [], 5)[0]
                assert os.read(master, 128) == (b"\x1b[1;31mout\x1b[0m" if colored else b"out")
            finally:
                os.close(master)
                os.close(slave)


def verify_archive(run, program):
    output, _ = run(program, "interop", status=42)
    wrapped, raw, archive = map(bytes.fromhex, output.decode("ascii").splitlines())
    assert zlib.decompress(wrapped) == zlib.decompress(raw, -15) == b"123456789"
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        assert z.testzip() is None
        assert z.namelist() == ["item", "目录/", "目录/世界.bin", "empty"]
        assert z.read("item") == b"123456789" and z.read("empty") == b""
        assert z.read("目录/世界.bin") == b"*" * 90000


def verify(compiler, root, crypto):
    root.mkdir(exist_ok=True, parents=True)
    env = dict(os.environ, VYX_STDLIB=str(TESTS.parent / "stdlib"))
    packages = ["format", "win32", "miniz"]
    if crypto:
        packages.append("security")
        clients = {"security": ["security_sdk", "collections"],
                   "sdk_combined": [pkg + "_sdk" for pkg in packages]}
    else:
        clients = {"format": ["format_sdk"], "win32": ["win32_sdk", "collections"],
                   "miniz": ["miniz_sdk", "collections"]}

    def run(*args, status=0, out=subprocess.PIPE, **extra):
        p = subprocess.run(args, cwd=root, stdout=out, stderr=subprocess.PIPE, timeout=180, env={**env, **extra})
        if p.returncode != status:
            raise AssertionError(f"{args}: {p.returncode} != {status}\n"
                                 + ((p.stdout or b"") + p.stderr).decode(errors="replace"))
        return p.stdout, p.stderr

    config = ['[project]', 'name = "sdk_examples"', f'default = "spec_{next(iter(clients))}"',
              '[dependencies]', 'collections = "std:collections"']
    config.extend(f'{pkg}_sdk = "std:{pkg}"' for pkg in packages)
    for pkg, deps in clients.items():
        client = TESTS / f"stdlib_{pkg}.vyx"
        config.extend([f"[targets.spec_{pkg}]", 'kind = "exe"',
                       f"sources = {json.dumps([client.as_posix()])}", f"deps = {json.dumps(deps)}"])
        if crypto:
            config.append(f'link_args = {json.dumps(["-L" + crypto.parent.as_posix()])}')
    (root / "Vyx.toml").write_text("\n".join(config) + "\n", encoding="utf-8")
    graph = json.loads(run(compiler, "metadata")[0])
    assert {edge["sdk"] for edge in graph["edges"]} == {"std:" + p for p in packages + ["collections"]}
    lock = (root / "Vyx.lock").read_bytes()
    for pkg in clients:
        receipt = root / f"{pkg}.txt"
        run(compiler, "build", "--target", "spec_" + pkg, "--locked", "--artifact-file", receipt, "-O2")
        program = Path(receipt.read_text(encoding="utf-8").strip())
        if crypto and os.name == "nt":
            # Allow an app-local runtime on hosts where PATH lookup is disabled.
            runtime = crypto.parent.parent / "bin"
            env["PATH"] = str(runtime) + os.pathsep + env.get("PATH", "")
            for dll in runtime.glob("libcrypto-3*.dll"):
                local = program.with_name(dll.name)
                if not local.exists() and local.drive.lower() == dll.drive.lower():
                    os.link(dll, local)
        stdout, stderr = run(program, status=42)
        if pkg == "sdk_combined":
            assert stdout.splitlines() == ["Vyx组合🌱".encode()] and not stderr
        elif pkg == "format":
            verify_console(run, program)
        elif pkg == "miniz":
            verify_archive(run, program)
        interfaces = program.parent.parent / "vyx" / "modules" / "interfaces"
        for dep in clients[pkg]:
            module = dep.partition("_sdk")[0]
            assert (interfaces / "std" / f"{module}.vyi").is_file(), (program, module)
        for body, diagnostic in INVALID.get(pkg, []):
            invalid = root / "invalid.vyx"
            invalid.write_text(f"module invalid; use std.{pkg}; use std.collections;\n{body}\n", encoding="utf-8")
            _, error = run(compiler, invalid, "--interface-root", interfaces, "--emit=mir", status=1)
            assert diagnostic.encode() in error, (body, error)
        print(f"{pkg} passed")
    assert (root / "Vyx.lock").read_bytes() == lock


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--crypto", type=Path, help="test security with the given OpenSSL 3 import library")
    args = parser.parse_args()
    binary = args.compiler.resolve()
    verify(binary, binary.parent / ("security-client" if args.crypto else "sdk-clients"), args.crypto)
