"""Exercise field projections and demand-driven lowering of versioned source modules."""
import argparse
import subprocess
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    cc = parser.parse_args().compiler.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        client = root / "client.vyx"
        current = root / "new.vyx"
        previous = root / "old.vyx"
        current.write_text('''@[version("2.0.0")] module Model;
pub struct Point { @[migrate("1.0.0", "2.0.0", "x")] left: i32 }
fn helper(p: Point) -> i32 { return p.left; }
pub fn measure() -> i32 {
    var p = Point { x: 4 }; p.x = 40; return helper(p);
}
''', encoding="utf8")
        previous.write_text('''@[version("1.0.0")] module Model;
pub fn historical() -> i32 { return 2; }
''', encoding="utf8")
        def compile_source(source, *args, error=None):
            proc = subprocess.run([cc, source, *args], cwd=root, capture_output=True, text=True)
            if error is None:
                assert proc.returncode == 0, proc.stderr
            else:
                assert proc.returncode != 0 and error in proc.stderr, proc.stderr
            return proc.stdout
        for old in (False, True):
            call = " + legacy()" if old else " + 2"
            client.write_text('module Client; use latest = Model.measure@2.0.0; '
                              'use legacy = Model.historical@1.0.0; '
                              'fn main() -> i32 { return latest()' + call + '; }', encoding="utf8")
            flags = ["--module-source", current, "--module-source", previous]
            code = compile_source(client, *flags)
            assert ("historical" in code) == old, code
            assert "helper" in code, code
            exe = root / "probe.exe"
            compile_source(client, *flags, "--emit=exe", "-o", exe)
            assert subprocess.run([exe]).returncode == 42
        current.write_text(current.read_text().replace('"2.0.0", "x"', '"3.0.0", "x"'),encoding="utf8")
        compile_source(current, error="migration destination version mismatch")


if __name__ == "__main__":
    main()
