"""Check copy, move and destruction at a separately compiled native C++ value boundary."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/dci"))
import dcib


def verify(compiler, clang, root):
    def run(*command, expected=0):
        result = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                env=dict(os.environ, VYX_PYTHON=sys.executable))
        assert result.returncode == expected, (command, result.returncode, result.stderr)
        return result

    triple = run(clang, "-dumpmachine").stdout.strip()
    (root / "native.hpp").write_text("""struct Token {
    int value;
    Token(int n) noexcept;
    Token(const Token &other) noexcept;
    Token(Token &&other) noexcept;
    ~Token() noexcept;
};
Token make_token(int n) noexcept;
int read_token(Token value) noexcept;
int take_token(Token value) noexcept;
/* dci-ownership
{"take_token(Token)":{"parameters":{"0":"move"}}}
dci-ownership-end */
""", encoding="utf8")
    (root / "native.cpp").write_text("""#include "native.hpp"
static int drops,copies,moves,live;
Token::Token(int n) noexcept:value(n){++live;}
Token::Token(const Token &x) noexcept:value(x.value){++live;++copies;}
Token::Token(Token &&x) noexcept:value(x.value){x.value=-1;++live;++moves;}
Token::~Token() noexcept {--live;++drops;}
Token make_token(int n) noexcept {return Token(n);}
int read_token(Token x) noexcept {return x.value;}
int take_token(Token x) noexcept {return x.value;}
extern "C" int counts(){return live==0 && drops==3 && copies==1 && moves==1;}
""", encoding="utf8")
    (root / "client.vyx").write_text("""module client; use binding;
extern "C" {fn counts()->i32;}
fn main()->i32 {
 let t = make_token(21); let a = read_token(&t); let b = take_token(t);
 if (counts() != 1) {return 9;} return a+b;
}
""", encoding="utf8")

    run(compiler, "dci", "adapter", "--language", "cpp", "native.hpp", "--toolchain", "clang",
        "--compiler", clang, "--extractor", clang, "--target", triple, "-o", "native.dcib")
    run(compiler, "dci", "convert", "native.dcib", "--module", "binding", "-o", "binding.vyx")
    run(compiler, "binding.vyx", "--emit=vyi", "-o", "binding.vyi")
    run(compiler, "binding.vyx", "--emit=obj", "-o", "binding.o")
    run(compiler, "client.vyx", "--interface", "binding.vyi", "--emit=obj", "-o", "client.o")
    run(clang, "--driver-mode=g++", "native.cpp", "binding.o", "client.o", "-o", "run.exe")
    run(str(root / "run.exe"), expected=42)
    source = (root / "client.vyx").read_text().replace("if (counts()", "read_token(&t); if (counts()")
    (root / "bad.vyx").write_text(source, encoding="utf8")
    assert "moved" in run(compiler, "bad.vyx", "--interface", "binding.vyi", expected=1).stderr

    contract = root / "native.dcib"
    measured = contract.read_bytes()
    for field, diagnostic in (("receiver", "unsupported destroy signature"),
                              ("return", "unsupported native scalar result ABI")):
        changed = dcib.decode(measured)
        symbols = changed["exports"]["symbols"]
        if field == "receiver":
            destroy = next(s for s in symbols if s["kind"] == "destructor")
            destroy["abi"]["receiver"]["this_adjust"] = 4
        else:
            reader = next(s for s in symbols if s["name"] == "read_token")
            reader["abi"]["return"].update(passing="indirect", size=4, alignment=4)
        contract.write_bytes(dcib.encode(changed))
        result = run(compiler, "binding.vyx", "--emit=obj", "-o", "invalid.o", expected=1)
        assert diagnostic in result.stderr, result.stderr
    contract.write_bytes(measured)

    header = root / "native.hpp"
    header.write_text(header.read_text()
                      .replace("Token(const Token &other) noexcept", "Token(const Token &other)")
                      .replace("Token(Token &&other) noexcept", "Token(Token &&other)")
                      .replace("Token(int n) noexcept", "Token(int n)")
                      + "\nint compare_tokens(Token a, Token b);\nToken project_token(Token a);\n", encoding="utf8")
    impl = root / "native.cpp"
    impl.write_text(impl.read_text().replace("static int drops", "static int failure; static int drops")
                    .replace("Token &x) noexcept:value(x.value){",
                             "Token &x):value(x.value){if (failure==41 && copies==1) throw 41;")
                    .replace("Token &&x) noexcept:value(x.value){",
                             "Token &&x):value(x.value){if (failure==43) throw 43;")
                    .replace("Token(int n) noexcept:value(n){",
                             "Token(int n):value(n){if (n==-44) throw 44;")
                    + '''
int compare_tokens(Token, Token) { throw 42; }
Token project_token(Token) { return Token(-44); }
extern "C" int enter(int);
int main() {
    for (failure=41; failure<=44; ++failure) {
        drops=copies=moves=0;
        try { enter(failure); return 1; }
        catch (int value) {
            int expected_copies = failure==42 ? 2 : failure==43 ? 0 : 1;
            if (value!=failure || live || moves || copies!=expected_copies || drops!=copies+1) return 2;
        }
    }
    return 42;
}
''', encoding="utf8")
    run(compiler, "dci", "adapter", "--language", "cpp", "native.hpp", "--toolchain", "clang",
        "--compiler", clang, "--extractor", clang, "--target", triple, "--boundary", "shared_abi", "-o", "eh.dcib")
    run(compiler, "dci", "convert", "eh.dcib", "--module", "binding", "-o", "eh.vyx")
    identity = "dci.eh.msvc-cxx.v1" if os.name == "nt" else "dci.eh.itanium-cxx.v1"
    eh = ["--dci-unwind", identity]
    run(compiler, "eh.vyx", "--emit=obj", "-o", "invalid.o", expected=1)
    run(compiler, "eh.vyx", *eh, "--emit=vyi", "-o", "eh.vyi")
    run(compiler, "eh.vyx", *eh, "--emit=obj", "-o", "eh.o")
    (root / "enter.vyx").write_text('''module caller; use binding;
@[dci_export(symbol="enter")] pub fn call(x:i32)->i32 {
    let t=make_token(x);
    if (x==43) { return take_token(t); }
    if (x==44) { let r=project_token(&t); return read_token(&r); }
    return compare_tokens(&t,&t);
}''', encoding="utf8")
    run(compiler, "enter.vyx", "--interface", "eh.vyi", *eh, "--emit=obj", "-o", "enter.o")
    run(clang, "--driver-mode=g++", "-fexceptions", "native.cpp", "enter.o", "eh.o", "-o", "eh.exe")
    run(str(root / "eh.exe"), expected=42)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--clang", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as root:
        verify(args.compiler.resolve(), args.clang, Path(root))
