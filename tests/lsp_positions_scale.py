"""Native CLI/LSP regression for indexed UTF-16 spans and stable doc anchors.

Run as tests/lsp_positions_scale.py <compiler> [--baseline <frozen compiler>].
The optional baseline uses only a tiny fixture: no large-library stress run.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from lsp import Client


def utf16(text):
    return len(text.encode("utf-16-le")) // 2


def fnv_anchor(row):
    pieces = [row["module"], row["owner"] or "", row["kind"], row["name"], row["signature"]]
    key = "\0".join(pieces).encode("utf-8")
    if row["kind"] == "module":
        key += b"\0" + Path(row["path"]).name.encode("utf-8")
    value = 14695981039346656037
    for byte in key:
        value = ((value ^ byte) * 1099511628211) & ((1 << 64) - 1)
    return f"symbol-{value or 1:016x}"


def doc_check(compiler, baseline, root):
    # Documentation is syntax-only, so identical declarations across source
    # fragments deliberately exercise repeated, exactly equal anchor bases.
    (root / "a.vyx").write_text("module collision;\npub fn same()->i32{return 1;}\n" * 1,
                                 encoding="utf-8")
    (root / "b.vyx").write_text("module collision;\n" +
                                 "pub fn same()->i32{return 2;}\n" * 8,
                                 encoding="utf-8")
    def read(exe):
        return subprocess.check_output([str(exe), "doc", "b.vyx", "a.vyx", "--format", "json"], cwd=root)
    raw = read(compiler)
    assert raw == read(compiler)
    if baseline:
        assert raw == read(baseline), "doc output/anchor stability differs from frozen implementation"
    symbols = json.loads(raw)["symbols"]
    counts = {}
    for row in symbols:
        base = fnv_anchor(row)
        ordinal = counts.get(base, 0)
        assert row["anchor"] == (base if ordinal == 0 else f"{base}-{ordinal}"), row
        counts[base] = ordinal + 1
    duplicates = [row for row in symbols if row["name"] == "same"]
    assert len(duplicates) == 9 and len({row["anchor"] for row in duplicates}) == 9
    assert len({row["anchor"] for row in symbols}) == len(symbols)


def lsp_check(compiler, root, *, edits):
    # Prefix puts four-byte code points around sparse checkpoint boundaries.
    # Include CR, LF and CRLF line terminators (and an empty final line).
    prefix = "/*" + ("a" * 124 + "😀" + "é") * 3 + "*/ "
    long_line = prefix + "pub fn first()->i32{return 1;}"
    source = "module positions;\r\r\n" + long_line + "\r\n" + \
             "pub struct R {pub value:i32}\r" + \
             "pub fn tail()->i32{return first();}\n"
    uri = (root / "positions.vyx").as_uri()
    ident = {"uri": uri}
    c = Client(compiler, root, os.environ.copy())
    try:
        init = c.request(1, "initialize", {"processId": None, "rootUri": root.as_uri(), "capabilities": {}})
        assert init["result"]["capabilities"]["positionEncoding"] == "utf-16"
        c.notify("initialized", {})
        c.notify("textDocument/didOpen", {"textDocument": {"uri": uri, "languageId": "vyx", "version": 1, "text": source}})
        diagnostics = c.diagnostics(uri, 1)
        assert diagnostics == [], diagnostics
        def rows(rid):
            res = c.request(rid, "textDocument/documentSymbol", {"textDocument": ident})
            assert "result" in res, res
            return res["result"]
        initial = rows(2)
        by_name = {row["name"]: row for row in initial}
        assert {"positions", "first", "R", "value", "tail"} <= by_name.keys(), initial
        first_range = by_name["first"]["location"]["range"]
        assert first_range["start"] == {"line": 2, "character": utf16(prefix)}, first_range
        assert first_range["end"] == {"line": 2, "character": utf16(long_line)}, first_range
        assert by_name["tail"]["location"]["range"]["start"] == {"line": 4, "character": 0}, by_name["tail"]
        if edits:
            # Invalid mid-surrogate edits are rejected rather than producing
            # malformed text; a following valid range still uses the old source.
            invalid = utf16(prefix[:prefix.index("😀")]) + 1
            c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": 2}, "contentChanges": [
                {"range": {"start": {"line": 2, "character": invalid}, "end": {"line": 2, "character": invalid}}, "text": "X"}]})
            digit = utf16(long_line[:long_line.index("return 1") + len("return ")])
            c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": 3}, "contentChanges": [
                {"range": {"start": {"line": 2, "character": digit}, "end": {"line": 2, "character": digit + 1}}, "text": "42"},
                {"range": {"start": {"line": 2, "character": 1000000}, "end": {"line": 2, "character": 1000000}}, "text": " /* EOL */"}]})
            assert c.diagnostics(uri, 3) == []
            changed = {row["name"]: row for row in rows(3)}
            assert changed["first"]["location"]["range"]["start"] == first_range["start"]
            assert changed["first"]["location"]["range"]["end"] == {"line": 2, "character": utf16(long_line) + 1}
            assert changed["tail"]["location"]["range"] == by_name["tail"]["location"]["range"]
            # A malformed lexical token produces no AST rows, but does not
            # close the LSP transport or suppress ordinary diagnostics.
            c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": 4}, "contentChanges": [{"text": "module positions;\n$"}]})
            assert c.diagnostics(uri, 4)
            assert rows(4) == []
            c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": 5}, "contentChanges": [{"text": source}]})
            assert c.diagnostics(uri, 5) == []
            assert rows(5) == initial
        assert c.request(99, "shutdown")["result"] is None
        c.notify("exit")
        assert c.proc.wait(timeout=10) == 0
        return initial
    finally:
        c.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("compiler", type=Path)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    compiler = args.compiler.resolve()
    baseline = args.baseline.resolve() if args.baseline else None
    with tempfile.TemporaryDirectory(prefix="vyx-positions-") as scratch:
        root = Path(scratch)
        doc_check(compiler, baseline, root)
        initial = lsp_check(compiler, root, edits=True)
        if baseline:
            assert initial == lsp_check(baseline, root, edits=False), "direct AST rows differ from baseline symbols"
    print("doc hash collision suffixes and LSP indexed CR/LF/CRLF, long UTF-16, invalid surrogate, EOL clamp, lexer recovery passed")


if __name__ == "__main__":
    main()
