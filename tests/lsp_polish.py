"""Compiler-backed incomplete completion, cross-root references and safe versioned rename."""
import argparse
import os
from pathlib import Path
import tempfile
import subprocess

from lsp import Client


def verify(compiler, cwd, env):
    src = cwd / "src"
    src.mkdir()
    dep = src / "dep.vyx"
    client = src / "client.vyx"
    more = src / "more.vyx"
    standalone = src / "standalone.vyx"
    dep_text = ("module dep;\npub fn exported(x:i32)->i32{return x;}\npub fn other()->i32{return 7;}\nfn hidden()->i32{return 0;}\n"
                "pub struct Meter { pub value:i32, hidden_field:i32 }\n"
                "impl Meter { pub fn new()->Self{return Self{value:3,hidden_field:0};}"
                "pub fn read(&self)->i32{return self.value;}"
                "pub fn bump(&mut self)->void{self.value=self.value+1;}"
                "fn secret(&self)->i32{return self.hidden_field;} }\n")
    client_text = ("module client;\nuse dep;\nfn main()->i32{\n"
                   "    var counter=1;\n    {let inside=2;}\n"
                   "    let v=dep.exported(counter);\n    return v;\n}\n")
    more_text = "module more;\nuse dep;\nfn calculate()->i32{let cb:fn(i32)->i32=dep.exported;return cb(4);}\n"
    standalone_text = "use dep;\nfn main()->i32{return dep.exported(5);}\n"
    texts = {dep: dep_text, client: client_text, more: more_text, standalone: standalone_text}
    for file, text in texts.items():
        file.write_text(text, encoding="utf-8")
    (cwd / "Vyx.toml").write_text(
        '[project]\nname="lsp_polish"\ndefault="client"\n'
        '[targets.dep]\nkind="static"\nsources=["src/dep.vyx"]\n'
        '[targets.client]\nsources=["src/client.vyx"]\ndeps=["dep"]\n'
        '[targets.more]\nkind="static"\nsources=["src/more.vyx"]\ndeps=["dep"]\n'
        '[targets.standalone]\nsources=["src/standalone.vyx"]\ndeps=["dep"]\n',
        encoding="utf-8")
    c = Client(compiler, cwd, env)
    delayed = []

    def await_message(predicate):
        for i, m in enumerate(delayed):
            if predicate(m):
                return delayed.pop(i)
        while True:
            m = c.receive()
            if predicate(m):
                return m
            delayed.append(m)

    def request(i, method, params=None):
        msg = {"jsonrpc": "2.0", "id": i, "method": method}
        if params is not None:
            msg["params"] = params
        c.send(msg)
        reply = await_message(lambda m: m.get("id") == i)
        return reply

    def notify_open(uri, text, version):
        c.notify("textDocument/didOpen", {"textDocument": {
            "uri": uri, "languageId": "vyx", "version": version, "text": text}})

    def notify_change(uri, text, version):
        c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": version},
                                          "contentChanges": [{"text": text}]})

    def diagnostics(uri, version):
        reply = await_message(lambda m: m.get("method") == "textDocument/publishDiagnostics"
                              and m["params"].get("uri") == uri
                              and m["params"].get("version") == version)
        return reply["params"]["diagnostics"]

    def ask(i, method, uri, line, character, **kw):
        return request(i, method, {"textDocument": {"uri": uri},
                                   "position": {"line": line, "character": character}, **kw})

    try:
        init = request(1, "initialize", {"processId": None, "rootUri": cwd.as_uri(),
                      "capabilities": {"workspace": {"workspaceEdit": {"documentChanges": True}}}})
        assert init["result"]["capabilities"]["completionProvider"]
        c.notify("initialized", {})
        uri = client.as_uri()
        notify_open(uri, client_text, 7)
        assert diagnostics(uri, 7) == []

        # Prior successful qualified call establishes exact module identity.
        partial = client_text.replace("dep.exported(counter)", "dep.exp(counter)")
        notify_change(uri, partial, 8)
        assert diagnostics(uri, 8)
        column = partial.splitlines()[5].index("exp") + 3
        items = ask(2, "textDocument/completion", uri, 5, column)["result"]
        labels = {x["label"] for x in items}
        assert "exported" in labels and "hidden" not in labels, items

        # Returning to valid source refreshes checked-history. Retyping a local
        # must see current lexical block, not out-of-scope earlier declarations.
        notify_change(uri, client_text, 9)
        assert diagnostics(uri, 9) == []
        partial_local = client_text.replace("exported(counter)", "exported(cou)")
        notify_change(uri, partial_local, 10)
        assert diagnostics(uri, 10)
        column = partial_local.splitlines()[5].index("cou") + 3
        items = ask(3, "textDocument/completion", uri, 5, column)["result"]
        labels = {x["label"] for x in items}
        assert "counter" in labels and "inside" not in labels, items

        # Fresh incomplete document has no history; bounded neutral-expression
        # compile probe still discovers actual checked local declarations.
        fallback_uri = (src / "unsaved.vyx").as_uri()
        fallback = "module fallback;\nfn main()->i32{let chosen=41;return cho;}\n"
        notify_open(fallback_uri, fallback, 1)
        assert diagnostics(fallback_uri, 1)
        column = fallback.splitlines()[1].index("cho;") + 3
        items = ask(4, "textDocument/completion", fallback_uri, 1, column)["result"]
        assert "chosen" in {x["label"] for x in items}, items
        c.notify("textDocument/didClose", {"textDocument": {"uri": fallback_uri}})

        # Typed receiver completion respects field/method visibility, actual
        # self receiver ABI and lexical mutation capability.
        recv_uri = (src / "receiver-unsaved.vyx").as_uri()
        recv_valid = "module receiver;\nuse dep;\nfn main()->i32{let meter=Meter::new();return meter.read();}\n"
        notify_open(recv_uri, recv_valid, 1)
        assert diagnostics(recv_uri, 1) == []
        recv_partial = recv_valid.replace("meter.read()", "meter.")
        notify_change(recv_uri, recv_partial, 2)
        assert diagnostics(recv_uri, 2)
        recv_column = recv_partial.splitlines()[2].index("meter.") + len("meter.")
        recv_items = ask(20, "textDocument/completion", recv_uri, 2, recv_column)["result"]
        labels = {x["label"] for x in recv_items}
        assert {"value", "read"} <= labels and not {"bump", "secret", "hidden_field", "new", "meter"} & labels, recv_items
        recv_mut = recv_valid.replace("let meter", "var meter")
        notify_change(recv_uri, recv_mut, 3)
        assert diagnostics(recv_uri, 3) == []
        recv_mut_partial = recv_mut.replace("meter.read()", "meter.")
        notify_change(recv_uri, recv_mut_partial, 4)
        assert diagnostics(recv_uri, 4)
        recv_column = recv_mut_partial.splitlines()[2].index("meter.") + len("meter.")
        recv_items = ask(21, "textDocument/completion", recv_uri, 2, recv_column)["result"]
        labels = {x["label"] for x in recv_items}
        assert {"value", "read", "bump"} <= labels and not {"secret", "hidden_field", "new"} & labels, recv_items
        # Switching the qualifier cannot reuse the previous receiver or offer
        # unrelated names from the lexical scope.
        qualified_old = recv_valid.replace("return meter.read();", "let number=2;return meter.read();")
        notify_change(recv_uri, qualified_old, 5)
        assert diagnostics(recv_uri, 5) == []
        qualified_new = qualified_old.replace("return meter.read();", "return number.;")
        notify_change(recv_uri, qualified_new, 6)
        assert diagnostics(recv_uri, 6)
        recv_column = qualified_new.splitlines()[2].index("number.") + len("number.")
        recv_items = ask(23, "textDocument/completion", recv_uri, 2, recv_column)["result"]
        # UFCS legitimately exposes the imported i32 receiver function, not
        # the earlier Meter members or unrelated zero-argument globals.
        assert [x["label"] for x in recv_items] == ["exported"], recv_items
        assert recv_items[0]["textEdit"]["newText"] == "exported()", recv_items
        chosen = qualified_new.replace("number.;", "number." + recv_items[0]["textEdit"]["newText"] + ";")
        notify_change(recv_uri, chosen, 7)
        assert diagnostics(recv_uri, 7) == []
        with tempfile.TemporaryDirectory(prefix="vyx-polish-ufcs-") as scratch:
            isolated = Path(scratch)
            (isolated / "receiver.vyx").write_text(chosen, encoding="utf-8")
            (isolated / "dep.vyx").write_text(dep_text, encoding="utf-8")
            manifest = isolated / "Vyx.toml"
            manifest.write_text('[project]\nname="ufcs_proof"\ndefault="app"\n'
                                '[targets.dep]\nkind="static"\nsources=["dep.vyx"]\n'
                                '[targets.app]\nkind="exe"\nsources=["receiver.vyx"]\ndeps=["dep"]\n', encoding="utf-8")
            ran = subprocess.run([str(compiler),"run","--manifest",str(manifest),"--target","app","-j","2"],cwd=isolated,env=env,capture_output=True,timeout=90)
            assert ran.returncode == 2, (ran.returncode,ran.stderr)
        c.notify("textDocument/didClose", {"textDocument": {"uri": recv_uri}})

        receiver_probe_uri = (src / "receiver-probe.vyx").as_uri()
        receiver_probe = "module receiverprobe;\nuse dep;\nfn main()->i32{let meter=Meter::new();let copied=meter.;return 0;}\n"
        notify_open(receiver_probe_uri, receiver_probe, 1)
        assert diagnostics(receiver_probe_uri, 1)
        probe_column = receiver_probe.splitlines()[2].index("meter.") + len("meter.")
        probe_items = ask(22, "textDocument/completion", receiver_probe_uri, 2, probe_column)["result"]
        assert {"value", "read"} <= {x["label"] for x in probe_items}, probe_items
        c.notify("textDocument/didClose", {"textDocument": {"uri": receiver_probe_uri}})
        notify_change(uri, client_text, 11)
        assert diagnostics(uri, 11) == []
        member = client_text.splitlines()[5].index("exported")
        refs = ask(5, "textDocument/references", uri, 5, member,
                   context={"includeDeclaration": True})["result"]
        expected = {dep.as_uri(), client.as_uri(), more.as_uri(), standalone.as_uri()}
        assert len(refs) == 4 and {r["uri"] for r in refs} == expected, refs
        prep = ask(6, "textDocument/prepareRename", uri, 5, member)["result"]
        assert prep["placeholder"] == "exported", prep
        rename_reply = ask(7, "textDocument/rename", uri, 5, member, newName="deliver")
        assert "result" in rename_reply, rename_reply
        edits = rename_reply["result"]["documentChanges"]
        assert {e["textDocument"]["uri"] for e in edits} == expected, edits
        for edit in edits:
            ident = edit["textDocument"]
            assert ident["version"] == (11 if ident["uri"] == uri else None), ident
            assert len(edit["edits"]) == 1
            change = edit["edits"][0]
            assert change["newText"] == "deliver"
            original = next(text for p, text in texts.items() if p.as_uri() == ident["uri"])
            line = original.splitlines()[change["range"]["start"]["line"]]
            assert line[change["range"]["start"]["character"]:change["range"]["end"]["character"]] == "exported"
        assert all(p.read_text(encoding="utf-8") == text for p, text in texts.items())

        local = client_text.splitlines()[5].index("counter")
        local_edit = ask(8, "textDocument/rename", uri, 5, local, newName="tally")["result"]["documentChanges"]
        assert len(local_edit) == 1 and local_edit[0]["textDocument"] == {"uri": uri, "version": 11}
        assert len(local_edit[0]["edits"]) == 2

        # Existing unrelated name blocks a possibly capturing rename.
        refused = ask(9, "textDocument/rename", uri, 5, member, newName="other")
        assert "error" in refused, refused
        assert request(10, "shutdown")["result"] is None
        c.notify("exit")
        assert c.proc.wait(timeout=10) == 0
    finally:
        c.close()
    print("LSP polish: incomplete checked-prior and probe completion, complete workspace cross-module refs, versioned validated global/local rename, no source writes passed")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--compiler", type=Path, required=True)
    p.add_argument("--clang")
    a = p.parse_args()
    env = os.environ.copy()
    if a.clang:
        env["VYX_CLANG"] = a.clang
    with tempfile.TemporaryDirectory(prefix="vyx-lsp-polish-") as tmp:
        verify(a.compiler.resolve(), Path(tmp), env)
