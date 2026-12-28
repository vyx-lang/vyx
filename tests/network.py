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
from time import monotonic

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
    started = monotonic()

    def kill_after(seconds):
        timer = Timer(seconds, child.kill)
        timer.start()
        return timer

    # The child flushes its actual listening port only after bind/listen.
    # Give startup and the protocol exchange separate bounded budgets so CI
    # scheduler delays before readiness cannot consume the handshake budget.
    timer = kill_after(30)
    try:
        banner = child.stdout.readline().strip()
        assert banner.isdigit() and 0 < int(banner) < 65536, (mode, banner)
        timer.cancel()
        timer.join()
        timer = kill_after(60)
        try:
            yield int(banner)
            assert child.wait(timeout=10) == 42, (mode, child.returncode, child.stdout.read())
        except Exception as exc:
            raise AssertionError(f"loopback {mode}: port={int(banner)}, elapsed={monotonic()-started:.2f}s, "
                                 f"server exit={child.poll()}, {exc}") from exc
    finally:
        timer.cancel()
        timer.join()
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
    with server(app, root, "http") as port, socket.create_connection(("127.0.0.1", port), 5) as conn:
        conn.sendall(req * 1000)
        data = read_all(conn)
        assert data.count(b"HTTP/1.1 200") == 1000 and data.count(b"Connection: close") == 1
        assert data.count(b"\r\n\r\nbody") == 1000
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
            print(f"WebSocket {mode}: loopback listener ready on port {port}", flush=True)
            with connect(f"{mode}://localhost:{port}/chat", proxy=None, open_timeout=30,
                         sock=socket.create_connection(("127.0.0.1", port), 10),
                         close_timeout=5, **options) as peer:
                print(f"WebSocket {mode}: handshake complete", flush=True)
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


def h2_checks(app, root):
    from h2.config import H2Configuration
    from h2.connection import H2Connection
    from h2.events import (ResponseReceived, StreamEnded, StreamReset, DataReceived,
                           ConnectionTerminated, RemoteSettingsChanged)
    from h2.settings import SettingCodes

    class Peer:
        def __init__(self, conn):
            self.conn = conn
            self.h2 = H2Connection(config=H2Configuration(client_side=True, header_encoding="utf8"))
            self.h2.initiate_connection()
            self.headers = {}
            self.bodies = {}
            self.completed = []
            self.resets = {}
            self.goaway = None
            self.max_streams = 0
            self.flush()

        def flush(self):
            data = self.h2.data_to_send()
            if data:
                self.conn.sendall(data)

        def request(self, stream, method, path, end=True, extra=()):
            scheme = "https" if isinstance(self.conn, ssl.SSLSocket) else "http"
            self.h2.send_headers(stream, [(":method", method), (":scheme", scheme),
                                          (":authority", "localhost"), (":path", path), *extra],
                                 end_stream=end)

        def until(self, done):
            self.flush()
            while not done():
                packet = self.conn.recv(65535)
                assert packet, (self.completed, self.resets, self.goaway)
                for event in self.h2.receive_data(packet):
                    if isinstance(event, ResponseReceived):
                        self.headers[event.stream_id] = dict(event.headers)
                    elif isinstance(event, DataReceived):
                        self.bodies.setdefault(event.stream_id, bytearray()).extend(event.data)
                        self.h2.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
                    elif isinstance(event, StreamEnded):
                        self.completed.append(event.stream_id)
                    elif isinstance(event, StreamReset):
                        self.resets[event.stream_id] = event.error_code
                    elif isinstance(event, ConnectionTerminated):
                        self.goaway = event.last_stream_id
                    elif isinstance(event, RemoteSettingsChanged):
                        self.max_streams = self.h2.remote_settings[SettingCodes.MAX_CONCURRENT_STREAMS]
                if self.goaway is None:
                    self.flush()

    for mode in ("h2c", "tls"):
        if mode == "tls" and not (root / "cert.pem").exists():
            continue
        with server(app, root, mode) as port, socket.create_connection(("127.0.0.1", port), 5) as sock:
            conn = sock
            if mode == "tls":
                trust = ssl.create_default_context(cafile=str(root / "cert.pem"))
                trust.set_alpn_protocols(["http/1.1", "h2"])
                conn = trust.wrap_socket(sock, server_hostname="localhost")
                assert conn.selected_alpn_protocol() == "h2"
            with conn:
                peer = Peer(conn)
                peer.request(1, "POST", "/echo", False, [("x-value", "first")])
                peer.h2.send_data(1, b"part")
                peer.request(3, "POST", "/echo", False, [("x-value", "second")])
                peer.h2.send_data(3, b"fast\0", end_stream=True)
                peer.until(lambda: 3 in peer.completed)
                assert peer.max_streams == 32 and peer.completed == [3]
                assert peer.bodies[3] == b"fast\0" and peer.headers[3]["x-value"] == "second"
                assert peer.headers[3]["x-host"] == "localhost" and "connection" not in peer.headers[3]
                peer.h2.send_data(1, b"2")
                peer.h2.send_headers(1, [("x-end", "yes")], end_stream=True)
                peer.request(5, "HEAD", "/head")
                peer.request(7, "GET", "/empty")
                peer.request(9, "POST", "/echo", False)
                peer.h2.reset_stream(9)
                peer.request(11, "GET", "/large")
                peer.until(lambda: len(peer.completed) == 5 or bool(peer.resets))
                assert not peer.resets and set(peer.completed) == {1, 3, 5, 7, 11}
                assert peer.bodies[1] == b"part2" and peer.headers[1]["x-value"] == "first"
                assert peer.headers[5]["content-length"] == "4" and not peer.bodies.get(5)
                assert peer.headers[7][":status"] == "204" and not peer.bodies.get(7)
                assert peer.bodies[11] == b"Z" * 195000
                # A stalled response must not block a different stream.
                peer.h2.update_settings({SettingCodes.INITIAL_WINDOW_SIZE: 0})
                peer.request(13, "GET", "/large")
                peer.request(15, "HEAD", "/head")
                peer.until(lambda: 15 in peer.completed)
                assert 13 in peer.headers and 13 not in peer.completed
                peer.h2.reset_stream(13)
                peer.h2.close_connection()
                peer.flush()

    # The default connection budget must survive repeated creation and
    # retirement of stream state, and identify the final accepted stream.
    with server(app, root, "h2c") as port, socket.create_connection(("127.0.0.1", port), 5) as sock:
        peer = Peer(sock)
        for start in range(0, 1000, 20):
            for index in range(start, start + 20):
                peer.request(index * 2 + 1, "GET", "/head")
            peer.until(lambda: len(peer.completed) == start + 20)
        peer.until(lambda: peer.goaway is not None)
        assert peer.goaway == 1999 and not peer.resets
        assert all(peer.bodies[stream] == b"body" for stream in range(1, 2000, 2))

    with server(app, root, "async") as port, socket.create_connection(("127.0.0.1", port), 5) as sock:
        peer = Peer(sock)
        peer.request(1, "GET", "/slow")
        peer.request(3, "GET", "/head")
        peer.until(lambda: len(peer.completed) == 2)
        assert peer.completed == [3, 1] and peer.bodies[1] == b"slow"
        peer.request(5, "GET", "/slow")
        peer.request(7, "GET", "/head")
        peer.until(lambda: 7 in peer.completed)
        peer.h2.reset_stream(5)
        peer.request(9, "GET", "/slow")
        peer.until(lambda: 9 in peer.completed)
        assert 5 not in peer.headers and peer.bodies[9] == b"slow"
        peer.h2.close_connection()
        peer.flush()

    if (root / "cert.pem").exists():
        with server(app, root, "async_tls") as port, socket.create_connection(("127.0.0.1", port), 5) as sock:
            trust = ssl.create_default_context(cafile=str(root / "cert.pem"))
            trust.set_alpn_protocols(["http/1.1"])
            with trust.wrap_socket(sock, server_hostname="localhost") as conn:
                assert conn.selected_alpn_protocol() == "http/1.1"
                conn.sendall(b"GET /head HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
                res = http.client.HTTPResponse(conn)
                res.begin()
                assert res.read() == b"body"

        # Abort one handshake, then use both negotiated protocols on the
        # same listener. Its stop predicate fires before the last job finishes.
        with server(app, root, "listener") as port:
            addr = ("127.0.0.1", port)
            with socket.create_connection(addr, 5):
                pass
            with socket.create_connection(addr, 5) as sock, trust.wrap_socket(sock, server_hostname="localhost") as conn:
                conn.sendall(b"GET /head HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
                res = http.client.HTTPResponse(conn)
                res.begin()
                assert res.read() == b"body"
            trust.set_alpn_protocols(["h2"])
            with socket.create_connection(addr, 5) as sock, trust.wrap_socket(sock, server_hostname="localhost") as conn:
                assert conn.selected_alpn_protocol() == "h2"
                peer = Peer(conn)
                peer.request(1, "GET", "/slow")
                peer.request(3, "GET", "/head")
                peer.until(lambda: len(peer.completed) == 2)
                assert peer.completed == [3, 1]
                peer.h2.close_connection()
                peer.flush()

    with server(app, root, "limited") as port, socket.create_connection(("127.0.0.1", port), 5) as sock:
        peer = Peer(sock)
        peer.request(1, "POST", "/echo", False)
        peer.h2.send_data(1, b"012345678", end_stream=True)
        peer.request(3, "GET", "/head")
        peer.until(lambda: 3 in peer.completed and 1 in peer.resets)
        assert peer.bodies[3] == b"body" and peer.resets[1] == 11
        peer.request(5, "GET", "/head")
        peer.until(lambda: peer.goaway is not None)
        assert peer.goaway == 5 and 5 in peer.completed, peer.completed

    with server(app, root, "limited") as port, socket.create_connection(("127.0.0.1", port), 5) as sock:
        peer = Peer(sock)
        peer.request(1, "POST", "/echo", False)
        peer.request(3, "GET", "/head", extra=[("x-big", "x" * 600)])
        peer.until(lambda: len(peer.resets) == 2)
        assert peer.resets[1] == 8 and peer.resets[3] == 11, peer.resets
        peer.request(5, "GET", "/large")
        peer.until(lambda: peer.goaway is not None)
        assert peer.goaway == 5 and peer.bodies[5] == b"Z" * 195000


def grpc_checks(app, root):
    import grpc
    from concurrent.futures import ThreadPoolExecutor

    # gRPC retains its own 64 KiB decoded metadata budget in both directions.
    metadata = (("x-large", "z" * 35000),)

    def echo(data, context):
        context.send_initial_metadata(metadata)
        return data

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
                "Echo": grpc.unary_unary_rpc_method_handler(echo),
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
                assert channel.unary_unary("/demo.Echo/Echo")(payload, metadata=metadata, timeout=7) == payload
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
    if not os.environ.get("VYX_NGHTTP2_LIBRARY", "").endswith("-NOTFOUND"):
        lib = os.environ.get("VYX_NGHTTP2_LIBRARY", "")
        if lib.endswith(".so.14"):
            (root / "libnghttp2.so").symlink_to(lib)
            os.environ["LIBRARY_PATH"] = os.pathsep.join([str(root), os.environ.get("LIBRARY_PATH", "")])
        if importlib.util.find_spec("h2"):
            http2 = build(compiler, root, "http2", ["http2", "network", "collections", "args", "tasks"])
            h2_checks(http2, root)
        if importlib.util.find_spec("grpc"):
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
