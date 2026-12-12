"""Integration checks for the native network SDK using loopback only."""
import argparse
from contextlib import contextmanager
import shutil
import socket
import ssl
import subprocess
from threading import Timer
from pathlib import Path
import tempfile

from services import build, check


def certificates(root):
    for name in ("cert", "other"):
        subprocess.run(["openssl", "req", "-newkey", "rsa:2048", "-x509", "-nodes",
                        "-keyout", "key.pem" if name == "cert" else "other.key", "-days", "1",
                        "-out", name + ".pem", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost"],
                       cwd=root, check=True, timeout=15, stderr=subprocess.PIPE)


@contextmanager
def server(app, root, mode):
    child = subprocess.Popen([app, mode], cwd=root, stdout=subprocess.PIPE)
    timer = Timer(20, child.kill)
    timer.start()
    try:
        banner = child.stdout.readline().strip()
        assert banner.isdigit(), (mode, banner)
        yield int(banner)
        assert child.wait(timeout=10) == 42, (mode, child.returncode, child.stdout.read())
    finally:
        timer.cancel()
        if child.poll() is None:
            child.kill()
        child.wait()
        child.stdout.close()


def client(app, root, mode, port):
    rc = subprocess.run([app, mode, str(port)], cwd=root, timeout=15).returncode
    assert rc == 42, (mode, rc)


def tls(app, root):
    trust = ssl.create_default_context(cafile=str(root / "cert.pem"))
    with server(app, root, "tls") as port, socket.create_connection(("127.0.0.1", port), 5) as conn:
        with trust.wrap_socket(conn, server_hostname="localhost") as secure:
            secure.sendall(b"ab\0cd")
            assert secure.recv(5) == b"ab\0cd"

    config = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    config.load_cert_chain(root / "cert.pem", root / "key.pem")
    for mode in ("tls", "untrusted", "wrongname"):
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(8)
            child = subprocess.Popen([app, mode, str(listener.getsockname()[1])], cwd=root)
            try:
                with listener.accept()[0] as conn:
                    conn.settimeout(8)
                    try:
                        with config.wrap_socket(conn, server_side=True) as peer:
                            assert mode == "tls"
                            assert peer.recv(5) == b"ab\0cd"
                            peer.sendall(b"ab\0cd")
                    except ssl.SSLError:
                        if mode == "tls":
                            raise
                assert child.wait(timeout=10) == 42, (mode, child.returncode)
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait()


def test(compiler, root):
    check(build(compiler, root, "network", ["network", "collections", "tasks"]))
    app = build(compiler, root, "web", ["network", "collections", "args"])
    if shutil.which("openssl"):
        certificates(root)
        tls(app, root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-network-") as scratch:
        test(args.compiler.resolve(strict=True), Path(scratch))
