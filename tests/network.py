"""Integration checks for the native network SDK using loopback only."""
import argparse
import os
import importlib.util
from contextlib import contextmanager
import json
import http.client
import http.server
import shutil
import socket
import ssl
import subprocess
from threading import Thread, Timer
from pathlib import Path
import tempfile

from services import build, check, sqlite_library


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


def http_checks(app, root):
    class Echo(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path == "/echo" and self.headers["X-Id"] == "42"
            assert self.rfile.read(int(self.headers["Content-Length"])) == b"ab\0cd"
            self.send_response(201)
            self.send_header("X-Peer", "ok")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"2\r\nab\r\n3\r\n\0cd\r\n0\r\n\r\n")

        def log_message(self, *args):
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Echo) as peer:
        peer.timeout = 8
        worker = Thread(target=peer.handle_request, daemon=True)
        worker.start()
        client(app, root, "http", peer.server_port)
        worker.join(10)

    for mode in ("http", "https"):
        if mode == "https" and not (root / "cert.pem").exists():
            continue
        with server(app, root, mode) as port:
            if mode == "https":
                trust = ssl.create_default_context(cafile=str(root / "cert.pem"))
                conn = http.client.HTTPSConnection("localhost", port, context=trust, timeout=5)
            else:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                data = [b"a", b"b\0cd"] if mode == "http" else b"ab\0cd"
                conn.request("POST", "/echo", data, {"X-Id": "42"}, encode_chunked=mode == "http")
                original = conn.sock
                res = conn.getresponse()
                assert (res.status, res.getheader("X-Server"), res.read()) == (201, "vyx", b"ab\0cd")
                assert not res.will_close and conn.sock is original
                conn.request("POST", "/echo", b"second", {"X-Id": "42", "Connection": "close"})
                res = conn.getresponse()
                assert res.will_close and res.read() == b"second"
            finally:
                conn.close()
    for invalid in (b"Content-Length: 1\r\nContent-Length: 2",
                    b"Transfer-Encoding: chunked\r\nContent-Length: 1",
                    b"Content-Length: 16777217"):
        with server(app, root, "http") as port, socket.create_connection(("127.0.0.1", port), 5) as conn:
            conn.sendall(b"POST /echo HTTP/1.1\r\nHost: localhost\r\n" + invalid + b"\r\n\r\n")
            code = b"413" if invalid.endswith(b"16777217") else b"400"
            assert conn.recv(64).startswith(b"HTTP/1.1 " + code + b" ")


def persistence_checks(app, root):
    def read_all(conn):
        chunks = []
        while True:
            data = conn.recv(8192)
            if not data:
                return b"".join(chunks)
            chunks.append(data)

    # One write containing multiple complete requests, one with trailers.
    with server(app, root, "http") as port, socket.create_connection(("127.0.0.1", port), 4) as conn:
        conn.sendall(b"HEAD /head HTTP/1.1\r\nHost: x\r\n\r\n"
                     b"POST /echo HTTP/1.1\r\nHost: x\r\nX-ID: 42\r\nTransfer-Encoding: chunked\r\n\r\n"
                     b"3\r\none\r\n0\r\nX-End: yes\r\n\r\n"
                     b"GET /empty HTTP/1.1\r\nHost: x\r\n\r\n"
                     b"POST /echo HTTP/1.1\r\nHost: x\r\nX-Id: 42\r\nContent-Length: 3\r\n"
                     b"Connection: keep-alive\r\nConnection: other, cLoSe\r\n\r\ntwo"
                     b"GET /ignored HTTP/1.1\r\nHost: x\r\n\r\n")
        data = read_all(conn)
        assert data.count(b"HTTP/1.1 ") == 4 and data.count(b"Connection: close") == 1, data
        assert b"Content-Length: 4\r\n" in data and b"\r\n\r\nHTTP/1.1 201" in data, data
        assert b"\r\n\r\noneHTTP/1.1 204 " in data and data.endswith(b"two"), data
        assert b"not a message" not in data and data.count(b"\r\n\r\nHTTP/1.1 201") == 2, data

    req = b"GET /head HTTP/1.1\r\nHost: x\r\n\r\n"
    with server(app, root, "limited") as port, socket.create_connection(("127.0.0.1", port), 4) as conn:
        conn.sendall(req * 3)
        data = read_all(conn)
        assert data.count(b"HTTP/1.1 200") == 2 and data.count(b"Connection: close") == 1
    with server(app, root, "limited") as port, socket.create_connection(("127.0.0.1", port), 4) as conn:
        conn.sendall(req)
        data = read_all(conn)
        assert data.count(b"HTTP/1.1") == 1 and data.endswith(b"body")
    for content, code in [
        (b"Host: x\r\nContent-Length: 6\r\nExpect: 100-continue\r\n\r\n", 413),
        (b"Host: x\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n3\r\ndef\r\n0\r\n\r\n", 413),
        (b"Host: x\r\nX-Large: " + b"x" * 140 + b"\r\n\r\n", 431),
        (b"Host: x\r\nContent-Length: 3\r\n\r\na", 408),
        (b"Host: x\r\nX-Partial: ", 408),
        (b"Host: x\r\nExpect: bogus\r\n\r\n", 417),
    ]:
        with server(app, root, "limited") as port, socket.create_connection(("127.0.0.1", port), 4) as conn:
            conn.sendall(b"POST /echo HTTP/1.1\r\n" + content)
            data = read_all(conn)
            assert data.startswith(f"HTTP/1.1 {code} ".encode()) and b"Connection: close" in data, data


def ws_checks(app, root):
    from websockets.sync.client import connect
    from websockets.sync.server import serve

    for mode in ("ws", "wss"):
        options = {}
        if mode == "wss":
            if not (root / "cert.pem").exists():
                continue
            options["ssl"] = ssl.create_default_context(cafile=str(root / "cert.pem"))
        with server(app, root, mode) as port:
            with connect(f"{mode}://localhost:{port}/chat", proxy=None, open_timeout=10,
                         sock=socket.create_connection(("127.0.0.1", port), 5),
                         close_timeout=5, **options) as peer:
                pong = peer.ping(b"id")
                assert pong.wait(5)
                peer.send(["你", "好"])
                assert peer.recv(5) == "你好"
                for payload in (bytes(range(256)), b"\x00" * 70000):
                    peer.send(payload)
                    assert peer.recv(5) == payload

    def echo(peer):
        for text in peer:
            peer.send(text)

    with serve(echo, "127.0.0.1", 0) as listener:
        thread = Thread(target=listener.serve_forever, daemon=True)
        thread.start()
        try:
            client(app, root, "ws", listener.socket.getsockname()[1])
        finally:
            listener.shutdown()
            thread.join(5)


def grpc_checks(app, root):
    import grpc
    from concurrent.futures import ThreadPoolExecutor

    def missing(request, context):
        context.abort(grpc.StatusCode.UNIMPLEMENTED, "缺少方法 %")

    for mode in ("grpc", "grpcs"):
        tls = mode == "grpcs"
        if tls and not (root / "cert.pem").exists():
            continue
        if tls:
            cert = (root / "cert.pem").read_bytes()
            key = (root / "key.pem").read_bytes()
        with ThreadPoolExecutor(max_workers=2) as pool:
            peer = grpc.server(pool)
            peer.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("demo.Echo", {
                "Echo": grpc.unary_unary_rpc_method_handler(lambda data, ctx: data),
                "Missing": grpc.unary_unary_rpc_method_handler(missing),
            }),))
            if tls:
                creds = grpc.ssl_server_credentials(((key, cert),))
                port = peer.add_secure_port("127.0.0.1:0", creds)
            else:
                port = peer.add_insecure_port("127.0.0.1:0")
            peer.start()
            try:
                client(app, root, mode, port)
            finally:
                peer.stop(0).wait(timeout=5)

        with server(app, root, mode) as port:
            addr = f"127.0.0.1:{port}"
            if tls:
                channel = grpc.secure_channel(addr, grpc.ssl_channel_credentials(cert),
                    options=(("grpc.ssl_target_name_override", "localhost"),))
            else:
                channel = grpc.insecure_channel(addr)
            with channel:
                payload = bytes(range(256)) * 550
                assert channel.unary_unary("/demo.Echo/Echo")(payload, timeout=7) == payload
                chunks = [b"", b"abc\0", b"xyz"]
                assert list(channel.stream_stream("/demo.Echo/Batch")(iter(chunks), timeout=7)) == chunks
                try:
                    channel.unary_unary("/demo.Echo/Missing")(b"", timeout=7)
                except grpc.RpcError as exc:
                    assert exc.code() == grpc.StatusCode.UNIMPLEMENTED, exc
                    assert exc.details() == "缺少方法 %", exc
                else:
                    raise AssertionError("missing gRPC status")


def notes_service(app, root):
    from concurrent.futures import ThreadPoolExecutor
    import sqlite3

    notes = [{"id": i, "body": f"note {i} ' ; --", "tags": ["中文", "shared"]} for i in range(8)]

    def request(data=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        try:
            conn.request("GET" if data is None else "POST", "/notes", data, {"Content-Type": "application/json"})
            res = conn.getresponse()
            return res.status, res.read()
        finally:
            conn.close()

    with server(app, root, "notes") as port, ThreadPoolExecutor(max_workers=8) as pool:
        written = list(pool.map(request, (json.dumps(note, ensure_ascii=False).encode() for note in notes)))
        assert all(status == 201 for status, _ in written), written
        assert request(json.dumps(notes[0]).encode())[0] == 409
        assert request(b"{broken")[0] == 400
        status, body = request()
        assert status == 200 and sorted(json.loads(body), key=lambda row: row["id"]) == notes
    db = sqlite3.connect(root / "notes.db")
    try:
        assert db.execute("SELECT count(*) FROM notes").fetchone() == (8,)
    finally:
        db.close()


def test(compiler, root):
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1,::1"
    check(build(compiler, root, "network", ["network", "collections", "tasks"]))
    app = build(compiler, root, "web", ["network", "collections", "args"])
    if shutil.which("openssl"):
        certificates(root)
        tls(app, root)
    http_checks(app, root)
    persistence_checks(app, root)
    if importlib.util.find_spec("websockets"):
        ws_checks(app, root)
    if importlib.util.find_spec("grpc") and not os.environ.get("VYX_NGHTTP2_LIBRARY", "").endswith("-NOTFOUND"):
        lib = os.environ.get("VYX_NGHTTP2_LIBRARY", "")
        if lib.endswith(".so.14"):
            (root / "libnghttp2.so").symlink_to(lib)
            os.environ["LIBRARY_PATH"] = os.pathsep.join([str(root), os.environ.get("LIBRARY_PATH", "")])
        rpc = build(compiler, root, "grpc", ["grpc", "network", "collections", "args"])
        grpc_checks(rpc, root)
    if os.name == "nt" or not os.environ.get("VYX_SQLITE_LIBRARY", "").endswith("-NOTFOUND"):
        sqlite_library(root)
        service = build(compiler, root, "service", ["network", "collections", "sqlite", "orm", "serde"])
        notes_service(service, root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-network-") as scratch:
        test(args.compiler.resolve(strict=True), Path(scratch))
