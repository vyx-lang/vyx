"""Exercise documentation through the installed native driver, no Python generator."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    compiler = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="vyx-doc-") as tmp:
        root = Path(tmp)
        source = root / "sample.vyx"
        source.write_text("""//! A module with <safe> text.
module examples.api;
/// Returns an integer. \x60answer()\x60 <script>alert(1)</script>.
///
/// \x60\x60\x60vyx
/// let v = answer();
/// // <tag> & text
/// \x60\x60\x60
pub fn answer() -> i32 { return 42; }
/// Hidden from ordinary docs.
fn helper() -> i32 { return 9; }
/**
 * Record docs with café & symbols.
 */
pub struct Pair {
    /// Left hand.
    pub left: i32,
    right: i32
}
pub enum State { Ready, Busy(i32) }
impl Pair {
    /// Read left member.
    pub fn get(&self) -> i32 { return self.left; }
    fn secret(&self) -> i32 { return self.right; }
}
""", encoding="utf-8")
        initial = source.read_bytes()

        def run(*args, good=True):
            p = subprocess.run([str(compiler), "doc", *map(str, args)], cwd=root,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            assert (p.returncode == 0) == good, (p.returncode, p.stderr.decode(errors="replace"))
            return p.stdout

        raw = run(source.name, "--format", "json")
        assert raw == run(source.name, "--format", "json")
        symbols = json.loads(raw)["symbols"]
        names = {entry["name"]: entry for entry in symbols}
        assert "answer" in names and names["answer"]["signature"] == "pub fn answer() -> i32"
        assert "let v = answer();" in names["answer"]["documentation"]
        assert "return 42" not in names["answer"]["signature"]
        assert names["Pair"]["documentation"].find("café") >= 0
        assert names["left"]["owner"] == "Pair" and "Left hand" in names["left"]["documentation"]
        assert names["get"]["owner"] == "Pair" and "Ready" in names and "Busy" in names
        assert not {"helper", "right", "secret"} & names.keys()
        assert "A module" in names["examples.api"]["documentation"]
        private_names = {entry["name"] for entry in json.loads(run(source.name, "--format", "json", "--private"))["symbols"]}
        assert {"helper", "right", "secret"} <= private_names
        md = run(source.name).decode()
        assert "## Index" in md and "\x60\x60\x60vyx" in md and "let v = answer();" in md
        assert "symbol-" in md
        html = run(source.name, "--format", "html").decode()
        assert "&lt;safe&gt;" in html and "café &amp; symbols" in html
        assert "<code>answer()</code>" in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "<script>" not in html
        assert '<pre><code class="language-vyx">let v = answer();' in html
        assert "// &lt;tag&gt; &amp; text" in html
        out = root / "api.json"
        assert run(source.name, "--format", "json", "-o", out) == b""
        assert out.read_bytes() == raw
        run(source.name, "-o", source, good=False)
        assert source.read_bytes() == initial
        assert run(source.name, "--format", "invalid", good=False) == b""
        run("absent.vyx", good=False)
        bad = root / "broken.vyx"
        bad.write_text("pub fn broken() -> i32 {", encoding="utf-8")
        run(bad, "-o", out, good=False)
        assert out.read_bytes() == raw
        assert source.read_bytes() == initial
        # The guarded output path cannot be an alternate name for an input.
        alias = root / "sample-hardlink.vyx"
        try:
            os.link(source, alias)
        except OSError:
            pass
        else:
            run(source.name, "-o", alias, good=False)
            alias.unlink()
        symlink = root / "sample-symlink.vyx"
        try:
            symlink.symlink_to(source)
        except OSError:
            pass
        else:
            run(source.name, "-o", symlink, good=False)
            symlink.unlink()
        assert source.read_bytes() == initial

        # Multi-module and overload identities remain stable even if an
        # unrelated source sorts before both in the project/path list.
        other = root / "other.vyx"
        other.write_text(
            "//! Module docs.\nmodule examples.other;\n"
            "pub fn answer() -> i32 { return 1; }\n"
            "pub fn answer(x: i32) -> i32 { return x; }\n",
            encoding="utf-8")
        multi = run(source.name, other.name, "--format", "json")
        assert multi == run(other.name, source.name, "--format", "json")
        rows = json.loads(multi)["symbols"]
        overloads = [entry for entry in rows if entry["name"] == "answer"]
        assert len(overloads) == 3 and len({entry["anchor"] for entry in overloads}) == 3
        assert len({entry["anchor"] for entry in rows}) == len(rows)
        original_anchor = names["answer"]["anchor"]
        assert next(entry for entry in overloads if entry["module"] == "examples.api")["anchor"] == original_anchor
        html_multi = run(source.name, other.name, "--format", "html").decode()
        for entry in rows:
            assert ('id="' + entry["anchor"] + '"') in html_multi
            assert ('href="#' + entry["anchor"] + '"') in html_multi
        pair_anchor = names["Pair"]["anchor"]
        assert ('href="#' + pair_anchor + '">Pair</a>') in html_multi

        # Manifest discovery honors target selection, recursive globs and
        # excludes generated/build files. It performs no compilation.
        project = root / "project"
        project.mkdir()
        src = project / "src"
        src.mkdir()
        (src / "a.vyx").write_bytes(initial)
        (src / "b.vyx").write_bytes(other.read_bytes())
        (project / "generated.vyx").write_text("pub fn unrelated() -> i32 { return 0; }", encoding="utf-8")
        manifest = project / "Vyx.toml"
        manifest.write_text(
            '[project]\nname = "doc-example"\ndefault = "app"\n'
            '[targets.app]\nkind = "static"\nsources = ["src/**/*.vyx", "@build/generated.vyx"]\n'
            '[targets.other]\nkind = "static"\nsources = ["generated.vyx"]\n',
            encoding="utf-8")
        project_rows = json.loads(run("--manifest", manifest, "--target", "app", "--format", "json"))["symbols"]
        assert len(project_rows) == len(rows)
        assert {entry["module"] for entry in project_rows} == {"examples.api", "examples.other"}
        run("--manifest", manifest, "--target", "missing", good=False)
        print("doc: AST signatures, symbol visibility, comments, HTML/Markdown/JSON, stable output, overwrite and errors passed")


if __name__ == "__main__":
    main()
