"""Exercise text ownership and compare console output as bytes."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile


def main():
    compiler = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "console.vyx"
        program = root / ("console.exe" if os.name == "nt" else "console")
        source.write_text('''fn main() -> i32 {
    print("");
    var s = String::from("测");
    s.push(0u8 as char);
    print(s);
    s.push_str("试");
    print(&s);
    print(" ${42} ${1.25f32} ${2.5f64}");
    return str_len(&s);
}
''', encoding="utf-8")
        subprocess.run([compiler, source, "--emit=exe", "-o", program], check=True)
        proc = subprocess.run([program], capture_output=True)
        assert proc.returncode == 7, (proc.returncode, proc.stderr)
        assert proc.stdout == "测\0测\0试 42 1.25 2.5".encode(), proc.stdout

        source.write_text("fn main() -> i32 { print(true); return 0; }", encoding="utf-8")
        proc = subprocess.run([compiler, source, "--emit=mlir"], capture_output=True)
        assert proc.returncode != 0 and b"expected shared str borrow" in proc.stderr, proc.stderr

        source.write_text("""fn print(value: i32) -> i32 { return value + 1; }
fn getArgs() -> i32 { return 41; }
fn main() -> i32 { return print(getArgs()); }
""", encoding="utf-8")
        subprocess.run([compiler, source, "--emit=exe", "-o", program], check=True)
        proc = subprocess.run([program], capture_output=True)
        assert (proc.returncode, proc.stdout) == (42, b""), proc


if __name__ == "__main__":
    main()
