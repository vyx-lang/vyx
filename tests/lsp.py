"""Exercise a genuine stdio LSP 3.17 session without an editor or network."""
import argparse
import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time


class Client:
    def __init__(self, compiler, cwd, env):
        self.proc = subprocess.Popen([compiler, "lsp"], cwd=cwd, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE)
        self.messages = queue.Queue()
        self.pending = []
        self.err = bytearray()
        self.th = threading.Thread(target=self._read, daemon=True)
        self.th.start()
        threading.Thread(target=lambda: self.err.extend(self.proc.stderr.read()), daemon=True).start()

    def _read(self):
        try:
            while True:
                header = {}
                while True:
                    line = self.proc.stdout.readline()
                    if line == b"":
                        self.messages.put(EOFError("server stdout closed"))
                        return
                    assert line.endswith(b"\r\n"), line
                    if line == b"\r\n":
                        break
                    key, value = line[:-2].split(b":", 1)
                    header[key.lower()] = value.strip()
                size = int(header[b"content-length"])
                data = self.proc.stdout.read(size)
                assert len(data) == size
                self.messages.put(json.loads(data))
        except Exception as exc:
            self.messages.put(exc)

    def send_raw(self, body, fragmented=False, content_type=None):
        header = b"Content-Length: " + str(len(body)).encode() + b"\r\n"
        if content_type is not None:
            header += b"Content-Type: " + content_type.encode("ascii") + b"\r\n"
        header += b"\r\n"
        if fragmented:
            for part in (header[:3], header[3:], body[:7], body[7:]):
                self.proc.stdin.write(part); self.proc.stdin.flush()
        else:
            self.proc.stdin.write(header + body); self.proc.stdin.flush()

    def send(self, message, fragmented=False):
        self.send_raw(json.dumps(message, ensure_ascii=False).encode("utf-8"), fragmented)

    def _next(self, timeout=30):
        reply = self.messages.get(timeout=timeout)
        if isinstance(reply, Exception):
            raise AssertionError((reply, self.err.decode(errors="replace"))) from reply
        return reply

    def receive(self):
        return self.pending.pop(0) if self.pending else self._next()

    def matching(self, predicate, timeout=30):
        for i, message in enumerate(self.pending):
            if predicate(message):
                return self.pending.pop(i)
        deadline = time.monotonic() + timeout
        while True:
            message = self._next(max(0.01, deadline-time.monotonic()))
            if predicate(message):
                return message
            self.pending.append(message)
            if time.monotonic() > deadline:
                raise AssertionError(('matching response timed out', self.pending[-10:], self.err.decode(errors='replace')))

    def request(self, request_id, method, params=None):
        req = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            req["params"] = params
        self.send(req)
        return self.matching(lambda reply: "id" in reply and reply.get("id") == request_id)

    def notify(self, method, params=None):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)

    def diagnostics(self, uri, version=None):
        reply = self.matching(lambda m: m.get("method") == "textDocument/publishDiagnostics"
                              and m["params"].get("uri") == uri
                              and (m["params"].get("version") == version if version is not None else "version" not in m["params"]))
        return reply["params"]["diagnostics"]

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=10)


def verify(compiler, cwd, env):
    workspace = cwd / "project"
    workspace.mkdir()
    src = workspace / "src"
    src.mkdir()
    disk_dep = src / "workdep.vyx"
    disk_dep.write_text("module workdep;\npub fn exported()->i32{return 42;}\npub fn other()->i32{return 7;}\nfn hidden()->i32{return 0;}\n", encoding="utf-8")
    (workspace / "Vyx.toml").write_text('[project]\nname = "lsp_workspace"\ndefault = "lib"\n[targets.lib]\nkind = "static"\nsources = ["src/*.vyx"]\n', encoding="utf-8")
    c = Client(compiler, cwd, env)
    try:
        # Keep malformed JSON and out-of-order requests from killing the server.
        c.send_raw(b"{")
        assert c.receive()["error"]["code"] == -32700
        c.send_raw(b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}', content_type="application/vscode-jsonrpc; charset=utf-16")
        invalid_encoding = c.receive()
        assert invalid_encoding["error"]["code"] == -32700 and "charset" in invalid_encoding["error"]["message"]
        for invalid_id in (None, 1.5, 2147483648):
            c.send({"jsonrpc":"2.0", "id":invalid_id, "method":"initialize", "params":{}})
            illegal = c.receive()
            assert illegal["id"] is None and illegal["error"]["code"] == -32600
        assert c.request(1, "textDocument/documentSymbol", {})["error"]["code"] == -32002
        c.send({"jsonrpc": "2.0", "id": "init-\u2603", "method": "initialize",
                "params": {"processId": None, "rootUri": workspace.as_uri(), "capabilities": {}}}, fragmented=True)
        init = c.receive()
        assert init["id"] == "init-\u2603", init
        caps = init["result"]["capabilities"]
        assert caps["positionEncoding"] == "utf-16"
        assert caps["textDocumentSync"]["change"] == 2
        assert caps["documentSymbolProvider"] and caps["documentFormattingProvider"] and caps["hoverProvider"]
        assert caps["definitionProvider"] and caps["referencesProvider"] and caps["renameProvider"]["prepareProvider"]
        assert caps["workspaceSymbolProvider"] and "completionProvider" in caps
        c.notify("initialized", {})
        c.send_raw(b'{"jsonrpc":"2.0","id":901,"method":"unknown/alias"}', content_type="application/vscode-jsonrpc; CHARSET = \"UTF8\"")
        assert c.receive()["error"]["code"] == -32601
        assert c.request(902, "$/cancelRequest", {"id":1})["error"]["code"] == -32601
        assert c.request(903, "initialized", {})["error"]["code"] == -32600
        assert c.request(904, "exit")["error"]["code"] == -32600
        uri = (cwd / "unsaved \u2603.vyx").as_uri()
        source = 'module demo;\n// \U0001f600 emoji\npub fn answer()->i32{return true;}\nfn main()->i32{return answer();}\n'
        disk = cwd / "unsaved \u2603.vyx"
        disk.write_text("NOT EDITOR CONTENT", encoding="utf-8")
        ident = {"uri": uri}
        c.notify("textDocument/didOpen", {"textDocument": {"uri": uri, "languageId": "vyx", "version": 1, "text": source}})
        errors = c.diagnostics(uri, 1)
        assert any(d["severity"] == 1 and d["range"]["start"]["line"] == 2 for d in errors), errors
        symbols = c.request(2, "textDocument/documentSymbol", {"textDocument": ident})["result"]
        assert {"demo", "answer", "main"} <= {s["name"] for s in symbols}, symbols
        assert next(s for s in symbols if s["name"] == "answer")["location"]["uri"] == uri
        hover = c.request(3, "textDocument/hover", {"textDocument": ident, "position": {"line": 2, "character": 9}})["result"]
        assert "pub fn answer()" in hover["contents"]["value"], hover
        # UTF-16 edit starts after the emoji, not after a UTF-8 byte.
        changes = [{"range": {"start": {"line": 1, "character": 6}, "end": {"line": 1, "character": 11}}, "text": "edited"},
                   {"range": {"start": {"line": 2, "character": 28}, "end": {"line": 2, "character": 32}}, "text": "42"}]
        c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": 2}, "contentChanges": changes})
        errors = c.diagnostics(uri, 2)
        assert errors == [], errors
        edits = c.request(4, "textDocument/formatting", {"textDocument": ident, "options": {"tabSize": 4, "insertSpaces": True}})["result"]
        assert len(edits) == 1
        new = edits[0]["newText"]
        assert "\U0001f600 edited" in new and "return 42;" in new, new
        assert edits[0]["range"]["start"] == {"line": 0, "character": 0}
        assert disk.read_text(encoding="utf-8") == "NOT EDITOR CONTENT"
        c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": 3}, "contentChanges": [{"text": new}]})
        assert c.diagnostics(uri, 3) == []
        assert c.request(5, "textDocument/formatting", {"textDocument": ident, "options": {"tabSize": 4, "insertSpaces": True}})["result"] == []
        c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": 4}, "contentChanges": [{"text": new}]})
        assert c.diagnostics(uri, 4) == []
        c.notify("textDocument/didClose", {"textDocument": ident})
        assert c.diagnostics(uri) == []
        assert c.request(6, "textDocument/documentSymbol", {"textDocument": ident})["error"]["code"] == -32602
        assert c.request(7, "unknown/method", {})["error"]["code"] == -32601
        # Checked compiler identities distinguish shadowing and actual overloads.
        sem_uri = (cwd / "semantic.vyx").as_uri()
        sem = ('module sem;\n'
               'fn pick(n:i32)->i32{return n;}\n'
               'fn pick(n:i64)->i32{return n as i32;}\n'
               'fn main()->i32{\n'
               '    var x=1;\n'
               '    x=x+2;\n'
               '    {let x=4;let q=pick(x);}\n'
               '    let v=pick(x);\n'
               '    let w=pick(1i64);\n'
               '    return v+w;\n'
               '}\n')
        sem_ident = {"uri": sem_uri}
        c.notify("textDocument/didOpen", {"textDocument": {"uri": sem_uri, "languageId": "vyx", "version": 1, "text": sem}})
        assert c.diagnostics(sem_uri, 1) == []
        lines = sem.splitlines()
        pos = lambda line, word: {"line": line, "character": lines[line].index(word)}
        ask = lambda req, method, position, **kw: c.request(req, method, {"textDocument": sem_ident, "position": position, **kw})
        outer_pos = pos(7, "x)")
        inner_pos = pos(6, "x)")
        outer_def = ask(10, "textDocument/definition", outer_pos)["result"]
        inner_def = ask(11, "textDocument/definition", inner_pos)["result"]
        assert outer_def["range"]["start"] == pos(4, "x="), outer_def
        assert inner_def["range"]["start"] == pos(6, "x="), inner_def
        ref_hover = ask(20, "textDocument/hover", outer_pos)["result"]
        assert "x: i32" in ref_hover["contents"]["value"] and "var x=1" in ref_hover["contents"]["value"], ref_hover
        completion = ask(21, "textDocument/completion", pos(7, "pick"))["result"]
        labels = [entry["label"] for entry in completion]
        assert "x" in labels and labels.count("pick") == 1 and not {"q","n","v","w"} & set(labels), labels
        pick32 = ask(12, "textDocument/definition", pos(7, "pick"))["result"]
        pick64 = ask(13, "textDocument/definition", pos(8, "pick"))["result"]
        assert pick32["range"]["start"] == pos(1, "pick"), pick32
        assert pick64["range"]["start"] == pos(2, "pick"), pick64
        refs = ask(14, "textDocument/references", outer_pos, context={"includeDeclaration": True})["result"]
        assert len(refs) == 4 and {r["range"]["start"]["line"] for r in refs} == {4, 5, 7}, refs
        prep = ask(15, "textDocument/prepareRename", outer_pos)["result"]
        assert prep["placeholder"] == "x", prep
        renamed = ask(16, "textDocument/rename", outer_pos, newName="outer")["result"]["changes"][sem_uri]
        assert len(renamed) == 4, renamed
        for e in sorted(renamed, key=lambda e: (e["range"]["start"]["line"], e["range"]["start"]["character"]), reverse=True):
            start, end = e["range"]["start"], e["range"]["end"]
            assert start["line"] == end["line"]
            line = lines[start["line"]]
            assert line[start["character"]:end["character"]] == "x"
            lines[start["line"]] = line[:start["character"]] + e["newText"] + line[end["character"]:]
        assert "var outer=1" in lines[4] and "outer=outer+2" in lines[5]
        assert "let x=4" in lines[6] and "pick(x)" in lines[6] and "pick(outer)" in lines[7]
        assert "error" in ask(17, "textDocument/rename", outer_pos, newName="v")
        assert "error" in ask(18, "textDocument/rename", pos(7, "pick"), newName="other")
        c.notify("textDocument/didClose", {"textDocument": sem_ident})
        assert c.diagnostics(sem_uri) == []

        # Qualified module navigation uses original member offsets retained
        # by module-token rewriting, not a text search.
        dep_uri = (cwd / "dep.vyx").as_uri()
        client_uri = (cwd / "client.vyx").as_uri()
        dep = "module dep;\npub fn answer()->i32{return 42;}\n"
        client = "module client;\nuse dep;\nfn main()->i32{return dep.answer();}\n"
        for u, text in ((dep_uri, dep), (client_uri, client)):
            c.notify("textDocument/didOpen", {"textDocument": {"uri": u, "languageId": "vyx", "version": 1, "text": text}})
            assert c.diagnostics(u, 1) == []
        cross = c.request(19, "textDocument/definition", {"textDocument": {"uri": client_uri}, "position": {"line": 2, "character": client.splitlines()[2].index("answer")}})["result"]
        assert cross["uri"] == dep_uri and cross["range"]["start"] == {"line": 1, "character": 7}, cross
        for u in (client_uri, dep_uri):
            c.notify("textDocument/didClose", {"textDocument": {"uri": u}})
            assert c.diagnostics(u) == []
        # Workspace symbols and actual dependency resolution for unopened files.
        disk_uri = disk_dep.as_uri()
        ws = c.request(22, "workspace/symbol", {"query": "EXPORT"})["result"]
        assert any(x["name"] == "exported" and x["location"]["uri"] == disk_uri for x in ws), ws
        workspace_client_uri = (src / "client.vyx").as_uri()
        workspace_client = "module workspaceclient;\nuse workdep;\nfn main()->i32{return workdep.exported();}\n"
        c.notify("textDocument/didOpen", {"textDocument": {"uri": workspace_client_uri, "languageId": "vyx", "version": 1, "text": workspace_client}})
        assert c.diagnostics(workspace_client_uri, 1) == []
        ident = {"uri": workspace_client_uri}
        position = {"line": 2, "character": workspace_client.splitlines()[2].index("exported")}
        disk_def = c.request(23, "textDocument/definition", {"textDocument": ident, "position": position})["result"]
        assert disk_def["uri"] == disk_uri and disk_def["range"]["start"] == {"line": 1, "character": 7}, disk_def
        qualified = c.request(24, "textDocument/completion", {"textDocument": ident, "position": position})["result"]
        assert {"exported", "other"} <= {x["label"] for x in qualified} and "hidden" not in {x["label"] for x in qualified}, qualified
        c.notify("textDocument/didClose", {"textDocument": ident})
        assert c.diagnostics(workspace_client_uri) == []
        overlay = disk_dep.read_text(encoding="utf-8").replace("exported", "overlay_symbol")
        c.notify("textDocument/didOpen", {"textDocument": {"uri": disk_uri, "languageId": "vyx", "version": 1, "text": overlay}})
        assert c.diagnostics(disk_uri, 1) == []
        assert not c.request(25, "workspace/symbol", {"query": "exported"})["result"]
        assert any(x["name"] == "overlay_symbol" for x in c.request(26, "workspace/symbol", {"query": "overlay_symbol"})["result"])
        c.notify("textDocument/didClose", {"textDocument": {"uri": disk_uri}})
        assert c.diagnostics(disk_uri) == []
        assert any(x["name"] == "exported" for x in c.request(27, "workspace/symbol", {"query": "exported"})["result"])
        assert "exported" in disk_dep.read_text(encoding="utf-8") and "overlay_symbol" not in disk_dep.read_text(encoding="utf-8")
        # A compiler context failure must not masquerade as no diagnostics.
        broken_uri = (cwd / "broken-context.vyx").as_uri()
        c.notify("textDocument/didOpen", {"textDocument": {"uri": broken_uri, "languageId": "vyx", "version": 1,
                 "text": "module broken;\nuse absent_dependency;\nfn main()->i32{return 0;}\n"}})
        context = c.diagnostics(broken_uri, 1)
        assert context and any("Compiler check incomplete" in d["message"] or "absent_dependency" in d["message"] for d in context), context
        c.notify("textDocument/didClose", {"textDocument": {"uri": broken_uri}})
        assert c.diagnostics(broken_uri) == []
        negative_uri = (cwd / "negative-version.vyx").as_uri()
        c.notify("textDocument/didOpen", {"textDocument": {"uri": negative_uri, "languageId": "vyx",
                 "version": -2, "text": "module negative;\nfn main()->i32{return 0;}\n"}})
        assert c.diagnostics(negative_uri, -2) == []
        c.notify("textDocument/didChange", {"textDocument": {"uri": negative_uri, "version": -1},
                 "contentChanges": [{"text": "module negative;\nfn main()->i32{return 0;}\n"}]})
        assert c.diagnostics(negative_uri, -1) == []
        c.notify("textDocument/didClose", {"textDocument": {"uri": negative_uri}})
        cleared = c.matching(lambda m: m.get("method") == "textDocument/publishDiagnostics" and m["params"].get("uri") == negative_uri and "version" not in m["params"])
        assert cleared["params"]["uri"] == negative_uri and "version" not in cleared["params"] and cleared["params"]["diagnostics"] == []
        assert c.request(8, "shutdown")["result"] is None
        assert c.request(9, "textDocument/documentSymbol", {})["error"]["code"] == -32600
        c.notify("exit")
        assert c.proc.wait(timeout=10) == 0, c.err
    finally:
        c.close()
    premature = Client(compiler, cwd, env)
    try:
        premature.notify("exit")
        assert premature.proc.wait(timeout=10) == 1
    finally:
        premature.close()
    print("LSP: lifecycle, UTF-16 sync, compiler diagnostics, workspace/overlays, exact symbols/hover/definition/references, verified rename, scoped completion, formatting and shutdown passed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--compiler", type=Path, required=True)
    ap.add_argument("--clang")
    args = ap.parse_args()
    env = os.environ.copy()
    if args.clang:
        env["VYX_CLANG"] = args.clang
    with tempfile.TemporaryDirectory(prefix="vyx-lsp-") as tmp:
        verify(args.compiler.resolve(), Path(tmp), env)
