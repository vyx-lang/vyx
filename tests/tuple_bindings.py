"""Run native tuple binding and iteration cases with each compiler stage."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


INVALID = [
    ("fn f() -> void { let (a,b) = 1; }", r"tuple"),
    ("fn f() -> void { let (a,b) = (1,); }", r"arity|count|length"),
    ("fn f() -> void { let (a,(b,c)) = (1,(2,3,4)); }", r"arity|count|length"),
    ("fn f() -> void { let (a,a) = (1,2); }", r"duplicate"),
    ("fn f() -> void { let (a,b) = (1,2); a = b; }", r"immutable|mutable|assign"),
    ("fn f() -> void { let (a,b): (i32,bool) = (1,2); }", r"bool|type"),
    ("fn f(s: String) -> String { let pair = (s, 0); let (a,_) = pair; return pair.0; }", r"moved|uninitialized"),
    ("fn f<'a,'b>(p: (&'a str,&'b str)) -> &'a str { let (_,b) = p; return b; }", r"lifetime"),
    ("fn f() -> void { for (a,b) in [1,2] {} }", r"tuple"),
    ("fn f(p: &(i32,i32)) -> void { let (x,_) = p; *x = 1; }", r"exclusive|mutable|shared"),
    ("fn f(x: &i32) -> &i32 { let p = (1,2); let (a,_) = &p; return a; }", r"borrow|lifetime"),
]


def verify(compiler):
    fixture = Path(__file__).with_name("tuple_bindings.vyx")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        exe = root / ("patterns.exe" if os.name == "nt" else "patterns")
        subprocess.run([compiler, fixture, "--emit=exe", "-o", exe], check=True)
        result = subprocess.run([exe, "A"], capture_output=True)
        if result.returncode != 42:
            raise RuntimeError(f"{compiler}: native case returned {result.returncode}: {result.stderr!r}")
        source = root / "invalid.vyx"
        for program, diagnostic in INVALID:
            source.write_text(program, encoding="utf-8")
            result = subprocess.run([compiler, source, "--emit=mlir"], capture_output=True, text=True)
            if result.returncode == 0 or not re.search(diagnostic, result.stderr, re.IGNORECASE):
                raise RuntimeError(f"{compiler}: {program}\nExpected {diagnostic!r}, got {result.stderr!r}")


if __name__ == "__main__":
    for path in sys.argv[1:]:
        verify(Path(path).resolve())
