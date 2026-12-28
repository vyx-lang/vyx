"""End-to-end LSP SDK auto-import, using real Content-Length stdio.

Simulates the standard client-side responsibility of applying WorkspaceEdit;
tests the native compiler afterwards. No user project or installed editor is
modified. Unsaved manifest buffers intentionally differ from disk bytes.
"""
import argparse
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import time
import tomllib
from urllib.parse import urlsplit
from urllib.request import url2pathname

from lsp import Client

COMMAND = "vyx.addSdkDependency"
SDK_DIAGNOSTIC = "VYXSDK001"
MATRIX = '''module app;
use std.math;
fn main()->i32 {
    let a = Matrix<f64,2,2>::from([[1,2],[3,4]]);
    let b = Matrix<f64,2,2>::from([[5,6],[7,8]]);
    let c = a.matmul(&b);
    if (c.data[0][0] != 19.0 || c.data[0][1] != 22.0 ||
        c.data[1][0] != 43.0 || c.data[1][1] != 50.0) { return 1; }
    return 0;
}
'''
BASE = "module app;\nfn main()->i32 {return 0;}\n"
TIMEOUT = 40


def uri_path(uri):
    parts = urlsplit(uri)
    assert parts.scheme == "file" and not parts.netloc, uri
    return Path(url2pathname(parts.path)).resolve()


def authorized_manifest_path(uri, manifest, workspace):
    """Normalize directory aliases, but only authorize the expected document.

    Resolve the parent's path rather than following a possibly symlinked
    manifest. Resolving both entire paths (or using samefile) would authorize
    an edit through another project's hardlink or manifest symlink.
    """
    path = uri_path(uri)
    expected = manifest.parent.resolve(strict=True) / manifest.name
    assert expected.is_relative_to(workspace), ("manifest outside workspace", expected, workspace)
    assert path == expected, ("unexpected or escaping edit path", path, expected)
    return path


def verify_manifest_path_aliases(root):
    """Exercise the client guard with actual filesystem identity/aliases."""
    workspace = root / "Long Workspace Name For Path Alias"
    nested = workspace / "nested"
    nested.mkdir(parents=True)
    manifest = workspace / "Vyx.toml"
    manifest.write_text("[project]\nname='alias'\n", encoding="utf-8")
    canonical = workspace.resolve(strict=True)
    # The old lexical absolute-path check rejected this equivalent spelling.
    alias = nested / ".." / "Vyx.toml"
    assert authorized_manifest_path(manifest.as_uri(), alias, canonical) == manifest.resolve()
    assert authorized_manifest_path(alias.as_uri(), manifest, canonical) == manifest.resolve()

    if os.name == "nt":
        import ctypes
        short_path = ctypes.windll.kernel32.GetShortPathNameW
        short_path.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint)
        short_path.restype = ctypes.c_uint
        needed = short_path(str(workspace), None, 0)
        if needed:
            buffer = ctypes.create_unicode_buffer(needed)
            written = short_path(str(workspace), buffer, needed)
            if written and written < needed:
                short = Path(buffer.value) / "Vyx.toml"
                assert short.samefile(manifest)
                assert authorized_manifest_path(manifest.as_uri(), short, canonical) == manifest.resolve()
                assert authorized_manifest_path(short.as_uri(), manifest, canonical) == manifest.resolve()
                if short.parent != workspace:
                    print("Windows short-name manifest path identity: PASS", flush=True)
                else:
                    print("Windows 8.3 spelling unavailable on this volume; directory alias guard verified", flush=True)
            else:
                print("Windows short-name fixture unavailable; directory alias guard verified", flush=True)
        else:
            print("Windows short-name fixture unavailable; directory alias guard verified", flush=True)

    def refused(uri, expected):
        try:
            authorized_manifest_path(uri, expected, canonical)
        except AssertionError:
            return
        raise AssertionError(("accepted unexpected manifest", uri, expected))

    outside = root / "Vyx.toml"
    outside.write_text(manifest.read_text(encoding="utf-8"), encoding="utf-8")
    refused(outside.as_uri(), manifest)
    other = nested / "Vyx.toml"
    other.write_text(manifest.read_text(encoding="utf-8"), encoding="utf-8")
    refused(other.as_uri(), manifest)
    # Same bytes, and even the same inode/file ID, is not permission to edit a
    # different project path. Do not loosen the guard to samefile alone.
    hardlink = root / "hardlink.toml"
    try:
        os.link(manifest, hardlink)
    except OSError:
        pass
    else:
        assert hardlink.samefile(manifest)
        refused(hardlink.as_uri(), manifest)
    manifest.unlink()
    try:
        manifest.symlink_to(outside)
    except OSError:
        pass
    else:
        refused(manifest.as_uri(), manifest)
    print("manifest directory aliases and distinct/escaping destinations: PASS", flush=True)


def text_at(text, pos):
    """LSP offsets are UTF-16 units, including non-BMP before an edit."""
    lines = text.splitlines(keepends=True)
    if pos["line"] == len(lines) and pos["character"] == 0:
        return len(text)
    assert 0 <= pos["line"] < len(lines), (pos, text)
    line = lines[pos["line"]]
    n = pos["character"] * 2
    raw = line.encode("utf-16-le")
    assert n <= len(raw), (pos, line)
    return sum(map(len, lines[:pos["line"]])) + len(raw[:n].decode("utf-16-le"))


def position(text, marker):
    end = text.index(marker) + len(marker)
    before = text[:end]
    return {"line": before.count("\n"),
            "character": len(before.rsplit("\n", 1)[-1].encode("utf-16-le")) // 2}


def text_edits(text, edits):
    regions = [(text_at(text, e["range"]["start"]),
                text_at(text, e["range"]["end"]), e["newText"]) for e in edits]
    regions.sort(key=lambda entry: (entry[0], entry[1]))
    for i, (start, end, _) in enumerate(regions):
        assert 0 <= start <= end <= len(text)
        if i:
            assert regions[i-1][1] <= start, regions
    for start, end, replacement in reversed(regions):
        text = text[:start] + replacement + text[end:]
    return text


def caps(apply_edit=True, versioned=True):
    return {
        "workspace": {"applyEdit": apply_edit,
                      "workspaceEdit": {"documentChanges": versioned}},
        "textDocument": {
            "completion": {"completionItem": {"snippetSupport": True}},
            "codeAction": {"codeActionLiteralSupport": {"codeActionKind": {"valueSet": ["quickfix"]}}},
        },
    }


class Editor(Client):
    def __init__(self, compiler, root, env, *, apply_edit=True, versioned=True):
        super().__init__(compiler, root, env)
        self.workspace = root.resolve(strict=True)
        self.manifest = (root / "Vyx.toml").absolute()
        self.docs = {}  # actual unsaved text, version, URI by canonical path
        self.applied = []
        self.requests = []
        self.reject_next = False
        self.counter = 100
        init = self.req("initialize", {"rootUri": root.as_uri(),
                                      "capabilities": caps(apply_edit, versioned)})
        self.capabilities = init["result"]["capabilities"]
        self.notify("initialized", {})

    def _next(self, timeout=TIMEOUT):
        # Consume every server request as an actual LSP client must. Incoming
        # applyEdit can arrive either before or after the command response.
        deadline = time.monotonic() + timeout
        while True:
            packet = super()._next(max(0.01, deadline-time.monotonic()))
            if packet.get("method") == "workspace/applyEdit":
                self.requests.append(packet)
                try:
                    if self.reject_next:
                        self.reject_next = False
                        self.send({"jsonrpc": "2.0", "id": packet["id"],
                                   "result": {"applied": False, "failureReason": "user declined edit"}})
                    else:
                        changes = self.apply_workspace_edit(packet["params"]["edit"])
                        self.applied.append(changes)
                        self.send({"jsonrpc": "2.0", "id": packet["id"],
                                   "result": {"applied": True}})
                except Exception as exc:
                    self.send({"jsonrpc": "2.0", "id": packet["id"],
                               "result": {"applied": False, "failureReason": repr(exc)}})
                    raise
            elif packet.get("method") == "client/registerCapability":
                self.send({"jsonrpc": "2.0", "id": packet["id"], "result": None})
            else:
                return packet

    def req(self, method, params=None):
        self.counter += 1
        return self.request(self.counter, method, params)

    def open(self, file, text=None, version=1, uri=None):
        path = file.resolve()
        if uri is None:
            uri = file.as_uri()
        if text is None:
            text = file.read_bytes().decode("utf-8")
        self.docs[path] = [text, version, uri]
        self.notify("textDocument/didOpen", {"textDocument": {
             "uri": uri, "languageId": "toml" if file.suffix == ".toml" else "vyx",
             "version": version, "text": text}})

    def change(self, file, text):
        doc = self.docs[file.resolve()]
        doc[0], doc[1] = text, doc[1] + 1
        self.notify("textDocument/didChange", {"textDocument": {"uri": doc[2], "version": doc[1]},
                                               "contentChanges": [{"text": text}]})
        return doc[1]

    def close_doc(self, file):
        doc = self.docs.pop(file.resolve())
        self.notify("textDocument/didClose", {"textDocument": {"uri": doc[2]}})

    def save(self, file):
        doc = self.docs[file.resolve()]
        file.write_bytes(doc[0].encode("utf-8"))
        self.notify("textDocument/didSave", {"textDocument": {"uri": doc[2]}})
        self.notify("workspace/didChangeWatchedFiles", {"changes": [{"uri": doc[2], "type": 2}]})

    def apply_workspace_edit(self, edit):
        """Validate version and destination before changing any buffer or file."""
        assert "documentChanges" in edit, ("expected versioned-capable WorkspaceEdit", edit)
        assert "changes" not in edit, edit
        originals = {}
        outputs = {}
        for change in edit["documentChanges"]:
            assert "textDocument" in change and "edits" in change, change
            ident = change["textDocument"]
            path = authorized_manifest_path(ident["uri"], self.manifest, self.workspace)
            assert path not in originals, ("duplicate TextDocumentEdit", edit)
            if path in self.docs:
                text, version, _ = self.docs[path]
                assert ident.get("version") == version, ("stale open manifest edit", ident, version)
            else:
                assert ident.get("version") is None, ("closed manifest version", ident)
                text = path.read_bytes().decode("utf-8")
            changed = text_edits(text, change["edits"])
            assert changed != text, ("no-op workspace edit", edit)
            tomllib.loads(changed)  # Must remain valid TOML.
            old_chars = iter(changed)
            assert all(any(c == got for got in old_chars) for c in text), ("existing manifest text removed/reordered", text, changed)
            originals[path] = text
            outputs[path] = changed
        assert outputs, edit
        for path, changed in outputs.items():
            if path in self.docs:
                self.change(path, changed)
            else:
                path.write_bytes(changed.encode("utf-8"))
                self.notify("workspace/didChangeWatchedFiles", {"changes": [{"uri": path.as_uri(), "type": 2}]})
        return outputs

    def quiet(self, duration=0.6):
        """Drain notifications briefly, processing all server requests."""
        try:
            self.matching(lambda m: False, timeout=duration)
        except (queue.Empty, AssertionError) as exc:
            if isinstance(exc, AssertionError):
                assert exc.args and isinstance(exc.args[0], tuple) and exc.args[0][0] == "matching response timed out", exc

    def wait_for(self, predicate, *, timeout=TIMEOUT):
        deadline = time.monotonic() + timeout
        while not predicate():
            remaining = deadline-time.monotonic()
            assert remaining > 0, ("condition timed out", self.requests, self.err.decode(errors="replace"))
            self.quiet(min(0.2, remaining))

    def request_count(self, count):
        self.wait_for(lambda: len(self.requests) >= count)
        assert len(self.requests) == count, self.requests

    def no_new_requests(self, count, duration=0.7):
        self.quiet(duration)
        assert len(self.requests) == count, self.requests

    def source_uri(self, file):
        return self.docs[file.resolve()][2]

    def complete(self, file, marker, label):
        text, _, uri = self.docs[file.resolve()]
        reply = self.req("textDocument/completion", {
            "textDocument": {"uri": uri}, "position": position(text, marker)})
        assert "error" not in reply, reply
        items = reply["result"]
        if isinstance(items, dict):
            items = items["items"]
        return next(item for item in items if item["label"] == label)

    def execute(self, file, sdk):
        return self.req("workspace/executeCommand", {
            "command": COMMAND, "arguments": [self.source_uri(file), sdk]})

    def code_actions(self, file, diagnostics):
        text, _, uri = self.docs[file.resolve()]
        return self.req("textDocument/codeAction", {
            "textDocument": {"uri": uri}, "range": {
                "start": {"line": 0, "character": 0},
                "end": position(text, text.rstrip("\r\n")),
            },
            "context": {"diagnostics": diagnostics, "only": ["quickfix"]},
        })

    def finish(self):
        assert self.req("shutdown")["result"] is None
        self.notify("exit")
        assert self.proc.wait(timeout=10) == 0

    def close(self):
        # SDK launcher may delegate to a native child on Windows. Graceful
        # LSP shutdown releases its working directory even if an assertion failed.
        if self.proc.poll() is None:
            try:
                self.finish()
            except Exception:
                if self.proc.stdin and not self.proc.stdin.closed:
                    self.proc.stdin.close()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        super().close()


def setup(root, manifest, source=BASE, *, name="main.vyx"):
    root.mkdir(parents=True, exist_ok=True)
    main = root / name
    main.parent.mkdir(parents=True, exist_ok=True)
    main.write_bytes(source.encode("utf-8"))
    (root / "Vyx.toml").write_bytes(manifest.encode("utf-8"))
    return main


def sdk_id(value):
    return value if isinstance(value, str) else value.get("sdk") if isinstance(value, dict) else None


def alias_for(doc, package):
    aliases = [k for k, v in doc.get("dependencies", {}).items() if sdk_id(v) == package]
    assert len(aliases) == 1, (package, aliases, doc)
    return aliases[0]


def manifest_text(path):
    return path.read_bytes().decode("utf-8")


MINIMAL = """# top comment: 用户保留
[project]
name = "app" # project comment
default = "app"

[targets.app]
kind = "exe"
sources = ["main.vyx"] # sources comment
"""


def verify_completion_and_compile(compiler, root, env):
    file = setup(root, MINIMAL, BASE)
    manifest = root / "Vyx.toml"
    ed = Editor(compiler, root, env)
    try:
        assert COMMAND in ed.capabilities["executeCommandProvider"]["commands"]
        assert ed.capabilities["codeActionProvider"]
        # Windows URI variants with encoded colon must map to actual disk source.
        uri = file.as_uri()
        if os.name == "nt":
            uri = re.sub(r"^(file:///)([A-Za-z]):", lambda m: m.group(1) + m.group(2).lower() + "%3A", uri)
        ed.open(file, uri=uri)
        assert ed.diagnostics(uri, 1) == []
        partial = BASE.replace("module app;", "module app;\nuse std.ma")
        ed.change(file, partial)
        item = ed.complete(file, "use std.ma", "std.math")
        assert item["textEdit"]["newText"].rstrip(";") == "std.math", item
        command = item["command"]
        assert command["command"] == COMMAND
        assert command["arguments"] == [uri, "std:math"], command
        # Suggestions themselves are never edits.
        ed.no_new_requests(0)
        assert manifest_text(manifest) == MINIMAL
        accepted = text_edits(partial, [item["textEdit"]])
        ed.change(file, accepted)
        response = ed.req("workspace/executeCommand", command)
        assert "error" not in response, response
        ed.request_count(1)
        updated = manifest_text(manifest)
        parsed = tomllib.loads(updated)
        alias = alias_for(parsed, "std:math")
        assert parsed["targets"]["app"]["deps"] == [alias]
        for preserved in ("# top comment: 用户保留", '[project]', 'name = "app" # project comment',
                          'sources = ["main.vyx"] # sources comment'):
            assert preserved in updated
        ed.change(file, MATRIX)
        ed.wait_for(lambda: any(m.get("method") == "textDocument/publishDiagnostics" and
            m["params"].get("uri") == uri and m["params"].get("diagnostics") == []
            and m["params"].get("version") == ed.docs[file.resolve()][1] for m in ed.pending))
        assert "error" not in ed.execute(file, "std:math")
        ed.no_new_requests(1)
        assert manifest_text(manifest) == updated
        ed.save(file)
        result = subprocess.run([str(compiler), "run", "--manifest", str(manifest), "--target", "app", "-j", "2"],
                                cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
        assert result.returncode == 0, (result.stdout, result.stderr)
        ed.finish()
    finally:
        ed.close()
    print("completion acceptance -> closed manifest edit -> diagnostics -> native matrix run: PASS", flush=True)


def verify_unsaved_shared(compiler, root, env):
    original = """# keep CRLF
[project]
name = "shared"
default = "app"
[dependencies]
math = "std:collections" # collision, preserve
[targets.app]
kind = "exe"
sources = ["src/*.vyx"]
deps = [
    "math", # existing comment 🧪
]
[targets.lib]
kind = "static"
sources = ["src/main.vyx"]
[targets.unrelated]
kind = "static"
sources = ["other.vyx"]
deps = ["math"] # not source owner
""".replace("\n", "\r\n")
    file = setup(root, original, name="src/main.vyx")
    (root / "other.vyx").write_text("module other;\npub fn test()->i32{0}\n")
    manifest = root / "Vyx.toml"
    ed = Editor(compiler, root, env)
    try:
        ed.open(manifest, original + "# unsaved only: 🦤\r\n", version=47)
        ed.open(file)
        ed.change(manifest, ed.docs[manifest.resolve()][0].replace('name = "shared"', 'name = "unsaved_shared"'))
        dirty = ed.docs[manifest.resolve()][0]
        ed.change(file, BASE.replace("module app;", "module app;\nuse std.math;"))
        ed.request_count(1)
        assert manifest_text(manifest) == original, "unsaved manifest was overwritten on disk"
        merged, ver, _ = ed.docs[manifest.resolve()]
        assert ver == 49, ("client applied wrong version", ver)
        assert "\n" not in merged.replace("\r\n", ""), "line-ending conversion"
        assert '# unsaved only: 🦤\r\n' in merged and "name = \"unsaved_shared\"" in merged
        parsed = tomllib.loads(merged)
        alias = alias_for(parsed, "std:math")
        assert alias != "math" and parsed["dependencies"]["math"] == "std:collections"
        assert parsed["targets"]["app"]["deps"] == ["math", alias] or parsed["targets"]["app"]["deps"] == [alias, "math"]
        assert parsed["targets"]["lib"]["deps"] == [alias]
        assert parsed["targets"]["unrelated"]["deps"] == ["math"]
        for unchanged in ("# collision, preserve", '# existing comment 🧪', 'deps = ["math"] # not source owner'):
            assert unchanged in merged
        assert merged.replace(alias, "") != dirty  # actual changes, not fake callback
        ed.no_new_requests(1)
        ed.execute(file, "std:math")
        ed.no_new_requests(1)
        ed.save(manifest)
        assert manifest_text(manifest) == merged
        # Manifest itself must not receive Vyx diagnostics.
        assert not any(m.get("method") == "textDocument/publishDiagnostics"
                       and m["params"]["uri"] == ed.source_uri(manifest)
                       and m["params"]["diagnostics"] for m in ed.pending)
        ed.finish()
    finally:
        ed.close()
    print("explicit use, unsaved latest manifest version, CRLF/comments/UTF-16, alias conflict, shared owners: PASS", flush=True)


def verify_quickfix_and_alias(compiler, root, env):
    manifest_source = MINIMAL + '\n[dependencies]\ncalc = { sdk = "std:math" } # existing SDK alias\n'
    file = setup(root, manifest_source, MATRIX)
    manifest = root / "Vyx.toml"
    ed = Editor(compiler, root, env)
    try:
        ed.open(file)
        diagnostics = ed.diagnostics(ed.source_uri(file), 1)
        sdk = [d for d in diagnostics if str(d.get("code")) == SDK_DIAGNOSTIC]
        assert sdk, diagnostics
        ed.no_new_requests(0)
        assert manifest_text(manifest) == manifest_source
        reply = ed.code_actions(file, sdk)
        assert "error" not in reply, reply
        actions = reply["result"]
        action = next((a for a in actions if "math" in a["title"].lower()), None)
        assert action, actions
        assert action.get("kind", "quickfix") == "quickfix"
        if "edit" in action:
            ed.apply_workspace_edit(action["edit"])
        else:
            command = action["command"]
            if isinstance(command, str):
                command = {"command": command, "arguments": action.get("arguments", [])}
            assert "error" not in ed.req("workspace/executeCommand", command)
            ed.request_count(1)
        text = manifest_text(manifest)
        doc = tomllib.loads(text)
        assert alias_for(doc, "std:math") == "calc" and doc["targets"]["app"]["deps"] == ["calc"]
        assert 'calc = { sdk = "std:math" } # existing SDK alias' in text
        ed.finish()
    finally:
        ed.close()
    print("didOpen never mutates; diagnostic quick-fix reuses inline SDK alias: PASS", flush=True)


def verify_reject_and_multiple(compiler, root, env):
    file = setup(root, MINIMAL)
    manifest = root / "Vyx.toml"
    ed = Editor(compiler, root, env)
    try:
        ed.open(file)
        ed.reject_next = True
        ed.change(file, BASE.replace("module app;", "module app;\nuse std.math;"))
        ed.request_count(1)
        assert manifest_text(manifest) == MINIMAL and not ed.applied
        ed.no_new_requests(1, 1.0)
        # Unrelated edit after a rejection is not a re-authorization.
        ed.change(file, ed.docs[file.resolve()][0] + "// unrelated typing\n")
        ed.no_new_requests(1, 1.0)
        assert manifest_text(manifest) == MINIMAL
        assert "error" not in ed.execute(file, "std:math")
        ed.request_count(2)
        assert alias_for(tomllib.loads(manifest_text(manifest)), "std:math")
        # Two complete imports in one edit, including package/module name mismatch.
        current = ed.docs[file.resolve()][0]
        ed.change(file, current.replace("use std.math;", "use std.math;\nuse std.collections;\nuse std.bits;"))
        ed.wait_for(lambda: all(any(sdk_id(v) == package for v in tomllib.loads(manifest_text(manifest))["dependencies"].values())
                                for package in ("std:collections", "std:std")))
        ed.quiet(0.6)
        parsed = tomllib.loads(manifest_text(manifest))
        assert set(parsed["targets"]["app"]["deps"]) == {alias_for(parsed, k) for k in ("std:math", "std:collections", "std:std")}
        before = manifest_text(manifest)
        count = len(ed.requests)
        # A syntactically valid but uninstalled package and a traversal-shaped ID.
        for bad in ("std:there_is_no_package_89ab", "../std:math", "std:../math"):
            ed.execute(file, bad)
        ed.no_new_requests(count)
        assert manifest_text(manifest) == before
        ed.finish()
    finally:
        ed.close()
    print("client rejection, no automatic retry, explicit retry, multi-import, actual std.bits package, invalid identities: PASS", flush=True)


def verify_refusals(compiler, root, env):
    for name, source, options, expected in (
        ("no_apply", MINIMAL, {"apply_edit": False}, MINIMAL),
        ("no_version", MINIMAL, {"versioned": False}, MINIMAL),
        ("malformed", MINIMAL + "\n[bad\n", {}, MINIMAL + "\n[bad\n"),
        ("no_owner", MINIMAL.replace('["main.vyx"]', '["other.vyx"]'), {}, MINIMAL.replace('["main.vyx"]', '["other.vyx"]')),
    ):
        project = root / name
        file = setup(project, source)
        manifest = project / "Vyx.toml"
        ed = Editor(compiler, project, env, **options)
        try:
            if name == "no_version":
                ed.open(manifest, source + "# unsaved\n", version=12)
            ed.open(file)
            ed.change(file, BASE.replace("module app;", "module app;\nuse std.math;"))
            ed.execute(file, "std:math")
            ed.no_new_requests(0)
            assert manifest_text(manifest) == expected
            ed.finish()
        finally:
            ed.close()
    # Symlink escape: never apply an edit to a manifest outside the workspace.
    outside = root / "external.toml"
    outside.write_bytes(MINIMAL.encode())
    project = root / "link_escape"
    file = setup(project, MINIMAL)
    manifest = project / "Vyx.toml"
    manifest.unlink()
    try:
        manifest.symlink_to(outside)
    except OSError as exc:
        print("symlink escape fixture skipped (OS permissions):", ascii(str(exc)), flush=True)
    else:
        ed = Editor(compiler, project, env)
        try:
            ed.open(file)
            ed.change(file, BASE.replace("module app;", "module app;\nuse std.math;"))
            ed.execute(file, "std:math")
            ed.no_new_requests(0)
            assert manifest_text(outside) == MINIMAL
            ed.finish()
        finally:
            ed.close()
    print("no apply capability, unsaved no version capability, malformed manifest, no target owner, symlink escape: PASS (if supported)", flush=True)


def verify_nested_and_trivia(compiler, root, env):
    outer = MINIMAL.replace('["main.vyx"]', '["nested/main.vyx"]')
    setup(root, outer, name="outer.vyx")
    nested = root / "nested"
    file = setup(nested, MINIMAL)
    outer_manifest = root / "Vyx.toml"
    nested_manifest = nested / "Vyx.toml"
    ed = Editor(compiler, root, env)
    ed.manifest = nested_manifest
    try:
        ed.open(file)
        fake = BASE.replace("module app;", "module app;\n// use std.math;\n/* use std.math; */")
        fake = fake.replace("return 0;", 'print("use std.math;");return 0;')
        ed.change(file, fake)
        ed.no_new_requests(0)
        assert manifest_text(nested_manifest) == MINIMAL
        partial = BASE.replace("module app;", "module app;\nuse std.ma")
        ed.change(file, partial)
        ed.no_new_requests(0)
        ed.change(file, BASE.replace("module app;", "module app;\nuse std.math;"))
        ed.request_count(1)
        doc = tomllib.loads(manifest_text(nested_manifest))
        assert doc["targets"]["app"]["deps"] == [alias_for(doc, "std:math")]
        assert manifest_text(outer_manifest) == outer, "parent workspace manifest must not be modified"
        ed.finish()
    finally:
        ed.close()
    print("actual nearest nested manifest, ignored incomplete use/comment/string, parent manifest unchanged: PASS", flush=True)

def verify_symbol_completion(compiler, root, env):
    # Existing use on opening must not itself alter a project. An actual
    # selection of one of its exported symbols is a new user decision.
    source = BASE.replace("module app;", "module app;\nuse std.math;")
    file = setup(root, MINIMAL, source)
    manifest = root / "Vyx.toml"
    ed = Editor(compiler, root, env)
    try:
        ed.open(file)
        diagnostics = ed.diagnostics(ed.source_uri(file), 1)
        assert any(str(d.get("code")) == SDK_DIAGNOSTIC for d in diagnostics), diagnostics
        ed.no_new_requests(0)
        partial = source.replace("return 0;", "let a=Ma; return 0;")
        ed.change(file, partial)
        item = ed.complete(file, "let a=Ma", "Matrix")
        assert item["kind"] == 22 and "Matrix" in item["textEdit"]["newText"], item
        command = item["command"]
        assert command["command"] == COMMAND and command["arguments"] == [ed.source_uri(file), "std:math"], item
        ed.no_new_requests(0)
        # Fill the snippet with valid generic/constructor arguments.
        ed.change(file, MATRIX)
        response = ed.req("workspace/executeCommand", command)
        assert "error" not in response, response
        ed.request_count(1)
        parsed = tomllib.loads(manifest_text(manifest))
        assert parsed["targets"]["app"]["deps"] == [alias_for(parsed, "std:math")]
        ed.finish()
    finally:
        ed.close()
    print("real Matrix export completion on existing unresolved import, command applies dependency: PASS", flush=True)

def verify_system_variant_owners(compiler, root, env):
    host = "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"
    other = "linux" if host == "windows" else "windows"
    declaration = f"""[project]
name = "variants"
default = "app"
[dependencies]
containers = "std:collections"
[targets.app]
kind = "exe"
sources = ["base.vyx"]
deps = ["containers"]
[targets.app.systems.{host}]
sources = ["platform.vyx"]
deps = ["containers"] # keep this existing variant dependency
[targets.app.systems.{other}]
sources = ["other.vyx"]
[targets.shared]
kind = "static"
sources = ["shared.vyx"]
[targets.shared.systems.{host}]
sources = ["platform.vyx"]
[targets.unrelated]
kind = "static"
sources = ["unrelated.vyx"]
[targets.unrelated.systems.{host}]
sources = ["other.vyx"]
[targets.unrelated.systems.{other}]
sources = ["platform.vyx"] # inactive system, never change
"""
    platform_source = BASE.replace("module app;", "module platform;")
    platform = setup(root, declaration, platform_source, name="platform.vyx")
    manifest = root / "Vyx.toml"
    base = root / "base.vyx"
    for name in ("base", "other", "shared", "unrelated"):
        (root / f"{name}.vyx").write_bytes(BASE.replace("module app;", f"module {name};").encode())
    ed = Editor(compiler, root, env)
    try:
        ed.open(platform)
        ed.change(platform, platform_source.replace("module platform;", "module platform;\nuse std.math;"))
        ed.request_count(1)
        changed = manifest_text(manifest)
        doc = tomllib.loads(changed)
        alias = alias_for(doc, "std:math")
        targets = doc["targets"]
        assert targets["app"]["deps"] == ["containers"], targets
        assert set(targets["app"]["systems"][host]["deps"]) == {"containers", alias}, targets
        assert "deps" not in targets["app"]["systems"][other], targets
        assert "deps" not in targets["shared"], targets
        assert targets["shared"]["systems"][host]["deps"] == [alias], targets
        assert "deps" not in targets["unrelated"], targets
        assert all("deps" not in variant for variant in targets["unrelated"]["systems"].values()), targets
        assert "# keep this existing variant dependency" in changed and "# inactive system, never change" in changed
        base_source = base.read_bytes().decode()
        ed.open(base)
        ed.change(base, base_source.replace("module base;", "module base;\nuse std.math;"))
        ed.request_count(2)
        new = tomllib.loads(manifest_text(manifest))
        assert set(new["targets"]["app"]["deps"]) == {"containers", alias}, new
        assert new["targets"]["app"]["systems"] == targets["app"]["systems"]
        assert new["targets"]["shared"] == targets["shared"]
        assert new["targets"]["unrelated"] == targets["unrelated"]
        ed.finish()
    finally:
        ed.close()
    print("exact active per-system source owners, inactive/unrelated variants untouched, base owner uses base deps: PASS", flush=True)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler", type=Path, required=True)
    p.add_argument("--clang")
    p.add_argument("--case", choices=("completion", "unsaved", "quickfix", "multi", "refusals", "nested", "symbol", "systems"))
    args = p.parse_args()
    env = dict(os.environ)
    if args.clang:
        env["VYX_CLANG"] = args.clang
    compiler = args.compiler.resolve(strict=True)
    cases = {
        "completion": verify_completion_and_compile,
        "unsaved": verify_unsaved_shared,
        "quickfix": verify_quickfix_and_alias,
        "multi": verify_reject_and_multiple,
        "refusals": verify_refusals,
        "nested": verify_nested_and_trivia,
        "symbol": verify_symbol_completion,
        "systems": verify_system_variant_owners,
    }
    with tempfile.TemporaryDirectory(prefix="vyx-manifest-path-alias-") as tmp:
        verify_manifest_path_aliases(Path(tmp))
    with tempfile.TemporaryDirectory(prefix="vyx-lsp-autoimport-") as tmp:
        for name, func in cases.items():
            if args.case and args.case != name:
                continue
            func(compiler, Path(tmp) / name, env)
    print("Vyx LSP SDK auto-import integration: PASS", flush=True)


if __name__ == "__main__":
    main()
