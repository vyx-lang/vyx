"""Check copy, move and destruction at a separately compiled native C++ value boundary."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DCI_TOOL = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/dci"))
import dcib


def verify(compiler, clang, root, hierarchy="plain"):
    # The same client, including its exceptional exits, must work for all three
    # native layouts. Access through Right exercises a nonzero base offset.
    inherited = hierarchy != "plain"
    shared_per_object = {"plain": 0, "multiple": 2, "diamond": 1}[hierarchy]
    virtual = "virtual " if hierarchy == "diamond" else ""
    bases = f"""
struct Payload {{ int tag; }};
int read_payload(Payload p) noexcept;
struct Shared {{
    int stamp;
    Shared() noexcept;
    ~Shared() noexcept;
}};
struct Left : {virtual}Shared {{
    virtual int left() const noexcept;
    virtual ~Left() noexcept;
}};
struct Right : {virtual}Shared {{
    virtual int right() const noexcept;
    virtual ~Right() noexcept;
}};
""" if inherited else ""

    def run(*command, expected=0):
        result = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                env=dict(os.environ, VYX_PYTHON="missing-python", VYX_DCI_DIRECT="missing-dci-tools"))
        assert result.returncode == expected, (command, result.returncode, result.stderr)
        return result

    triple = run(clang, "-dumpmachine").stdout.strip()
    definition = "struct Token : Left, Right, Payload" if inherited else "struct Token"
    overrides = "int right() const noexcept override;" if inherited else ""
    header = bases + definition + " {\n" + overrides + """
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
"""
    (root / "native.hpp").write_text(header, encoding="utf8")
    base_impl = """
int read_payload(Payload p) noexcept { return p.tag; }
static int shared_live, shared_made;
Shared::Shared() noexcept : stamp(17) { ++shared_live; ++shared_made; }
Shared::~Shared() noexcept { --shared_live; }
Left::~Left() noexcept = default;
Right::~Right() noexcept = default;
int Left::left() const noexcept { return -1; }
int Right::right() const noexcept { return -2; }
int Token::right() const noexcept { return value + Right::stamp - 17; }
static int observe(const Right &r) { return r.right(); }
""" if inherited else """
static int shared_live, shared_made;
static int observe(const Token &t) { return t.value; }
"""
    source = f'#include "native.hpp"\nconstexpr int shared_per_object = {shared_per_object};\n' + base_impl + """
static int drops,copies,moves,live;
Token::Token(int n) noexcept:value(n){++live;}
Token::Token(const Token &x) noexcept:value(x.value){++live;++copies;}
Token::Token(Token &&x) noexcept:value(x.value){x.value=-1;++live;++moves;}
Token::~Token() noexcept {--live;++drops;}
Token make_token(int n) noexcept {return Token(n);}
int read_token(Token x) noexcept {return observe(x);}
int take_token(Token x) noexcept {return observe(x);}
extern "C" int counts(){return shared_made==3*shared_per_object && shared_live==0 && live==0 && drops==3 && copies==1 && moves==1;}
"""
    (root / "native.cpp").write_text(source, encoding="utf8")
    client = """module client; use binding;
extern "C" {fn counts()->i32;}
fn main()->i32 {
 let t = make_token(21); let a = read_token(&t); let b = take_token(t);
 if (counts() != 1) {return 9;} return a+b;
}
"""
    if inherited:
        client = client.replace("let t =", "if (read_payload(Payload { tag: 9 }) != 9) { return 1; } let t =")
    (root / "client.vyx").write_text(client, encoding="utf8")

    run(*DCI_TOOL, "adapter", "--language", "cpp", "native.hpp", "--toolchain", "clang",
        "--compiler", clang, "--extractor", clang, "--target", triple, "-o", "native.dcib")
    contract = root / "native.dcib"
    document = dcib.decode(contract.read_bytes())
    document["source"]["language"] = "foreign-producer"
    contract.write_bytes(dcib.encode(document))
    run(*DCI_TOOL, "convert", "native.dcib", "--module", "binding", "-o", "binding.vyx")
    run(compiler, "binding.vyx", "--emit=vyi", "-o", "binding.vyi")
    run(compiler, "binding.vyx", "--emit=obj", "-o", "binding.o")
    run(compiler, "client.vyx", "--interface", "binding.vyi", "--emit=obj", "-o", "client.o")
    run(clang, "--driver-mode=g++", "native.cpp", "binding.o", "client.o", "-o", "run.exe")
    run(str(root / "run.exe"), expected=42)
    source = (root / "client.vyx").read_text().replace("if (counts()", "read_token(&t); if (counts()")
    (root / "bad.vyx").write_text(source, encoding="utf8")
    assert "moved" in run(compiler, "bad.vyx", "--interface", "binding.vyi", expected=1).stderr

    measured = contract.read_bytes()
    cases = [("receiver", "unsupported destroy signature"), ("return", "unsupported native scalar result ABI"),
             ("cleanup", "storage or lifecycle plan differs from the declaration")]
    if inherited:
        cases.extend([("deleting", "DCI native value symbol missing from contract"),
                      ("subobject", "lifecycle operation requires a complete receiver")])
    if hierarchy == "diamond" and os.name == "nt":
        cases.extend([("missing_flag", "hidden parameter plan"), ("wrong_flag", "hidden parameter plan")])
    for field, diagnostic in cases:
        changed = dcib.decode(measured)
        symbols = changed["exports"]["symbols"]
        layout = next(l for l in changed["exports"]["layouts"] if l["type_name"] == "Token")
        if field == "deleting":
            unsafe = "??_GToken@@UEAAPEAXI@Z" if os.name == "nt" else "_ZN5TokenD0Ev"
            operation = layout["lifecycle"]["destroy"]
            destructor = next(s for s in symbols if s["link_name"] == operation["link_name"])
            destructor["link_name"] = destructor["mangled"] = operation["link_name"] = unsafe
            layout["lifecycle"]["operations"]["destroy"]["symbol"] = unsafe
        elif field in {"missing_flag", "wrong_flag"}:
            constructor = next(s for s in symbols if s["link_name"] == layout["lifecycle"]["copy_construct"]["link_name"])
            hidden = constructor["abi"]["hidden_parameters"]
            if field == "missing_flag":
                hidden.clear()
            else:
                hidden[0]["value"] = 0
        elif field in {"receiver", "subobject"}:
            destroy = next(s for s in symbols if s["kind"] == "destructor" and s["owner"] == "Token")
            if field == "receiver":
                destroy["abi"]["receiver"]["this_adjust"] = 4
            else:
                destroy["abi"]["receiver"]["object_scope"] = "subobject"
        else:
            reader = next(s for s in symbols if s["name"] == "read_token")
            if field == "cleanup":
                plan = reader["abi"]["parameters"][0]
                plan["cleanup"] = "caller" if plan["cleanup"] == "callee" else "callee"
            else:
                reader["abi"]["return"].update(passing="indirect", size=4, alignment=4)
        contract.write_bytes(dcib.encode(changed))
        result = run(compiler, "binding.vyx", "--emit=obj", "-o", "invalid.o", expected=1)
        assert diagnostic in result.stderr, (hierarchy, field, result.stderr)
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
        drops=copies=moves=shared_made=0;
        try { enter(failure); return 1; }
        catch (int value) {
            int expected_copies = failure==42 ? 2 : failure==43 ? 0 : 1;
            int attempts = failure==43 ? 2 : 3;
            if (shared_made!=attempts*shared_per_object) return 3;
            if (value!=failure || shared_live || live || moves || copies!=expected_copies || drops!=copies+1) return 2;
        }
    }
    return 42;
}
''', encoding="utf8")
    run(*DCI_TOOL, "adapter", "--language", "cpp", "native.hpp", "--toolchain", "clang",
        "--compiler", clang, "--extractor", clang, "--target", triple, "--boundary", "shared_abi", "-o", "eh.dcib")
    run(*DCI_TOOL, "convert", "eh.dcib", "--module", "binding", "-o", "eh.vyx")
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
    for hierarchy in ("plain", "multiple", "diamond"):
        with tempfile.TemporaryDirectory(prefix="vyx-dci-" + hierarchy + "-") as root:
            verify(args.compiler.resolve(), args.clang, Path(root), hierarchy)
