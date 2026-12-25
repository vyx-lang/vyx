"""Verify compiler diagnostics on a pipe, in a terminal, and across source units."""
import errno
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ANSI = re.compile(rb"\x1b\[[0-9;]+m")


def terminal_stderr(command, root, env):
    import pty
    import select
    import termios
    import threading

    master, slave = pty.openpty()
    # Compare diagnostic bytes, not host PTY output processing (CR/LF or tabs).
    terminal = termios.tcgetattr(slave)
    terminal[1] = terminal[1] & ~termios.OPOST
    termios.tcsetattr(slave, termios.TCSANOW, terminal)
    os.set_blocking(master, False)
    output = bytearray()
    errors = []
    done = threading.Event()

    def drain():
        try:
            while True:
                ready, _, _ = select.select([master], [], [], 0.05)
                if not ready:
                    if done.is_set():
                        break
                    continue
                try:
                    chunk = os.read(master, 4096)
                except BlockingIOError:
                    continue
                except OSError as error:
                    if error.errno == errno.EIO and done.is_set():
                        break
                    raise
                if not chunk:
                    break
                output.extend(chunk)
        except Exception as error:
            errors.append(error)

    # Darwin can discard unread PTY output when the last slave closes.
    # Keep our slave open while draining the child concurrently; after the
    # child exits, stop on an empty queue rather than waiting for hangup/EOF.
    reader = threading.Thread(target=drain, daemon=True)
    try:
        assert os.isatty(slave), "openpty did not provide a terminal slave"
        reader.start()
        try:
            result = subprocess.run(command, cwd=root, env=env, stdout=subprocess.PIPE,
                                    stderr=slave, timeout=20)
        finally:
            done.set()
            reader.join(timeout=5)
        assert not reader.is_alive(), "terminal output reader did not drain"
        if errors:
            raise errors[0]
        assert result.returncode == 1 and result.stdout == b"", result
        return bytes(output).replace(b"\r\n", b"\n")
    finally:
        os.close(slave)
        os.close(master)


def verify(compiler, root):
    env = dict(os.environ, TERM="xterm")
    for key in ("NO_COLOR", "VYX_COLOR"):
        env.pop(key, None)

    def write(name, text):
        (root / name).write_bytes(text.encode("utf-8"))

    def run(*args, config=env, status=1):
        result = subprocess.run([compiler, *args], cwd=root, env=config, capture_output=True, timeout=20)
        assert result.returncode == status, result
        if status != 0:
            assert result.stdout == b"", result
        return result.stderr.replace(b"\r\n", b"\n")

    filename = "type error.vyx"
    write(filename, "fn f() -> i32 {\r\n\tlet value: i32 = true;\r\n\treturn value;\r\n}\r\n")
    plain = run(filename)
    assert plain.startswith(b"type error.vyx:2:19: error[E0301]: expected i32, found bool\n"), plain
    assert b"2 | \tlet value: i32 = true;\n" in plain and b"^\nhelp: " in plain, plain
    assert not ANSI.search(plain), plain
    forced = run("--color=always", filename)
    assert b"\x1b[1;31merror[E0301]\x1b[0m" in forced and b"\x1b[1;32mhelp\x1b[0m" in forced, forced
    assert ANSI.sub(b"", forced) == plain, forced
    assert run(filename, config=dict(env, VYX_COLOR="always")) == forced
    assert run("--color=never", filename, config=dict(env, VYX_COLOR="always")) == plain
    invalid_option = run("--color=rainbow", filename)
    assert b"vyxc: error[E0001]: --color expects auto, always or never" in invalid_option, invalid_option
    missing_file = run("absent.vyx")
    assert missing_file.startswith(b"absent.vyx: error[E0003]: "), missing_file
    if os.name == "posix":
        # Distinguish a PTY transport problem from the compiler's auto color.
        control = [sys.executable, "-c", "import os; assert os.isatty(2); "
                   "os.write(2, b'\\x1b[31mtty-probe\\x1b[0m\\n'); raise SystemExit(1)"]
        control_output = terminal_stderr(control, root, env)
        assert control_output == b"\x1b[31mtty-probe\x1b[0m\n", control_output
        command = [compiler, filename]
        auto = terminal_stderr(command, root, env)
        assert ANSI.search(auto) and auto == forced, auto
        no_color = terminal_stderr(command, root, dict(env, NO_COLOR="1"))
        assert no_color == plain, no_color
        dumb = terminal_stderr(command, root, dict(env, TERM="dumb"))
        assert dumb == plain, dumb
        never = terminal_stderr([compiler, "--color=never", filename], root, env)
        assert never == plain, never

    write("syntax.vyx", "fn f() -> i32 {\n    return 1\n}\n")
    syntax = run("syntax.vyx")
    assert b"syntax.vyx:3:1: error[E0101]: expected ;, found }" in syntax, syntax
    assert b"help: terminate the preceding declaration or statement with ';'" in syntax, syntax
    write("syntax.vyx", "fn f() -> i32 {\n    return 1;\n}\n")
    assert not run("syntax.vyx", status=0)

    # A character access goes through StringChars.width in the SDK. The
    # user-facing diagnostic must still point to the original expression.
    text_errors = [
        ('const S = "🌱";\nconst C = S[1];', "[1]", "0304", b"character index", b"char_count()"),
        ('const C = str_byte("x", 1);', "1);", "0304", b"byte index", b"len()"),
        ('const C = "a界"[2..4];', "[2", "0305", b"UTF-8 character boundaries", b"is_char_boundary"),
        ('const C = "x".slice(1, 2);', "slice", "0305", b"out of bounds", b"start <= end"),
        ('static_assert(comptime {\n    let s = String::from("界");\n    s[1] == \'a\'\n});',
         "[1]", "0304", b"character index", b"char_count()"),
        ('static_assert(comptime {\n    let s = String::from("界");\n    s.slice(0, 1) == ""\n});',
         "slice", "0305", b"UTF-8 character boundaries", b"is_char_boundary"),
        ('fn first(s: &str) -> char {\n    s[1]\n}\nconst C = first("🌱");',
         "[1]", "0304", b"character index", b"char_count()"),
        ('const C = "a界"[str_byte("x", 1) as usize];', "1)", "0304", b"byte index", b"len()"),
    ]
    for source, marker, code, problem, suggestion in text_errors:
        write("text.vyx", source + "\n")
        prefix = source[:source.index(marker)]
        line = 1 + prefix.count("\n")
        column = 1 + len(prefix.split("\n")[-1].encode("utf-8"))
        detail = run("text.vyx")
        assert detail.startswith(f"text.vyx:{line}:{column}: error[E{code}]: ".encode()), detail
        assert problem in detail.splitlines()[0] and b"help: " in detail and suggestion in detail, detail
        assert b"String.vyx" not in detail, detail

    write("lex.vyx", "// header\n  /* unclosed\n")
    lex = run("lex.vyx")
    assert b"lex.vyx:2:3: error[E0100]: unterminated comment" in lex, lex
    assert b"help: close the block comment with '*/'" in lex, lex

    write("names.vyx", "fn f() -> i32 {\n    return missing();\n}\n")
    names = run("names.vyx")
    assert b"names.vyx:2:12: error[E0203]: unknown function 'missing'" in names, names
    assert b"import the module that declares the function" in names, names

    write("assign.vyx", "fn f() -> i32 {\n    let value = 1;\n    value = 42;\n    return value;\n}\n")
    assign = run("assign.vyx")
    assert b"assign.vyx:3:5: error[E0401]: assignment requires var 'value'" in assign, assign
    assert b"assign.vyx:2:9: note: binding declared here" in assign, assign
    assert b"help: declare this binding with `var`" in assign, assign
    write("assign.vyx", "fn f() -> i32 { var value = 1; value = 42; return value; }\n")
    assert not run("assign.vyx", status=0)

    write("move.vyx", "fn f(x: String) -> String {\n    let moved = x;\n    return x;\n}\n")
    move = run("move.vyx")
    assert b"move.vyx:3:12: error[E0402]: use of moved or possibly moved value 'x'" in move, move
    assert b"note: binding declared here" in move and b"help: borrow before transferring ownership" in move, move

    before = 'fn f() -> i32 { let text = "中文"; return '
    write("unicode.vyx", before + "false; }\n")
    unicode_error = run("unicode.vyx").decode("utf-8")
    assert unicode_error.startswith(f"unicode.vyx:1:{len(before.encode('utf-8')) + 1}: error[E0301]"), unicode_error
    assert "    | " + " " * (len(before) + 2) + "^" in unicode_error, unicode_error

    write("main part.vyx", "module split;\nfn main() -> i32 { return other(); }\n")
    write("other part.vyx", "module split;\n\nfn other() -> i32 {\n    return false;\n}\n")
    merged = run("main part.vyx", "other part.vyx")
    assert b"other part.vyx:4:12: error[E0301]: expected i32, found bool" in merged, merged
    assert b"4 |     return false;" in merged, merged

    write("async.vyx", "use std.tasks;\nasync fn f(x: i32) -> i32 {\n    return false;\n}\n")
    tasks = Path(__file__).resolve().parents[1] / "stdlib" / "tasks" / "tasks.vyx"
    asynchronous = run("async.vyx", "--module-source", tasks)
    assert b"async.vyx:3:12: error[E0301]: expected i32, found bool" in asynchronous, asynchronous
    assert b"3 |     return false;" in asynchronous, asynchronous
    # Anonymous primary files have no module name; private frame hooks must
    # still use the generated source map, never compare a missing name handle.
    for jobs in (1, 4):
        assert run("--jobs", str(jobs), "async.vyx", "--module-source", tasks) == asynchronous
    write("async.vyx", "use std.tasks;\nasync fn f(x: i32) -> i32 {\n    return x;\n}\n")
    for jobs in (1, 4):
        assert not run("--jobs", str(jobs), "async.vyx", "--module-source", tasks, status=0)

    for level, code, color, status in (("info", "I0501", 36, 0), ("warning", "W0501", 33, 0), ("error", "E0501", 31, 1)):
        write("legacy.vyx", f'@[discard(logLevel={level},"use the new entry point")] '
              'fn old() -> i32 { return 0; }\nfn f() -> i32 { return old(); }\n')
        diagnostic = run("--color=always", "legacy.vyx", status=status)
        assert b"legacy.vyx:2:" in diagnostic, diagnostic
        assert f"\x1b[1;{color}m{level}[{code}]\x1b[0m".encode() in diagnostic, diagnostic
        assert b"use the new entry point" in diagnostic, diagnostic


if __name__ == "__main__":
    for executable in sys.argv[1:]:
        with tempfile.TemporaryDirectory(prefix="vyx diagnostics ") as directory:
            verify(Path(executable).resolve(strict=True), Path(directory))
