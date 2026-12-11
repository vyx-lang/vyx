"""Discard diagnostics follow the selected declaration through source and interfaces."""
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    compiler = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        def run(source, *args, expected=0):
            proc = subprocess.run([compiler, source, *args], cwd=root, capture_output=True, text=True)
            assert proc.returncode == expected, (proc.args, proc.stdout, proc.stderr)
            return proc

        (root/"api.vyx").write_text('''module Api;
@[discard(logLevel=warning,"call new_func")] pub fn func(x:i32) -> i32 {return x;}
pub fn func(x:bool) -> i32 {return 42;}
@[discard(logLevel=error,desc="blocked legacy API")] pub fn blocked() -> i32 {return 0;}
@[discard("generic legacy")] pub fn identity<T>(x:T) -> T {return x;}
pub struct Item { @[discard("legacy field")] pub old:i32, pub current:i32 }
impl Item { @[discard("legacy method")] pub fn obsolete(&self) -> i32 {return 1;} }
''', encoding="utf8")
        assert not run("api.vyx", "--emit=vyi", "-o", "api.vyi").stderr
        for option, provider in (("--module-source","api.vyx"),("--interface","api.vyi")):
            def probe(body, expected=0):
                (root/"client.vyx").write_text("use Api; use alias = Api.func; fn main()->i32 {" + body + "}", encoding="utf8")
                return run("client.vyx",option,provider,expected=expected)
            assert not probe("return alias(true);").stderr
            msg = probe("return alias(42);").stderr
            assert "client.vyx:1:" in msg and msg.count("warning[W0501]:")==1 and "call new_func" in msg, msg
            blocked = probe("return blocked();",1).stderr
            assert "error[E0501]:" in blocked and "blocked legacy API" in blocked, blocked
            msg = probe("return identity(42);").stderr
            assert msg.count("generic legacy")==1, msg
            msg = probe("var x=Item{old:40,current:1}; x.old=41; return x.old+x.obsolete();").stderr
            assert msg.count("legacy field")==3 and msg.count("legacy method")==1, msg
        (root/"dispatch.vyx").write_text("""trait T {
    @[discard(logLevel=info, "trait member")] fn legacy(&self)->i32;
}
struct N { n:i32 }
impl T for N { fn legacy(&self)->i32 {return self.n;} }
fn call(x:&dyn T)->i32 {return x.legacy();}
fn main()->i32 {let n=N{n:21}; return call(&n)+n.legacy();}""", encoding="utf8")
        diagnostics = run("dispatch.vyx").stderr
        assert diagnostics.count("info[I0501]:") == 2 and diagnostics.count("trait member") == 2, diagnostics
        for attr, expected in (('logLevel=warn', 'logLevel'), ('logLevel=error,logLevel=warning','duplicate'),
                               ('"one",desc="two"','duplicate')):
            (root/"invalid.vyx").write_text(f"@[discard({attr})] fn old()->i32 {{return 0;}}", encoding="utf8")
            assert expected in run("invalid.vyx", expected=1).stderr
        (root/"unused.vyx").write_text('''extern "C" {fn missing()->i32;}
@[discard(logLevel=error,"no use")] pub fn old()->i32 {return missing();}
fn main()->i32 {return 42;}''',encoding="utf8")
        assert not run("unused.vyx","--emit=exe","-o","unused.exe").stderr
        assert subprocess.run([root/"unused.exe"]).returncode == 42

        (root / "math.vyx").write_text('''@[version("2.0.0")] module Math;
@[migrate("1.0.0","2.0.0", fromSig=fn sum(i32,i32)->i32;, desc="renamed")]
@[discard(logLevel=warning,"use add")] pub fn legacy(a:i32,b:i32)->i32 {return a+b;}
@[migrate("1.0.0","2.0.0", fromSig=fn sum(bool,bool)->i32;)]
pub fn flags(a:bool,b:bool)->i32 {return 42;}
''', encoding="utf8")
        assert not run("math.vyx", "--emit=vyi", "-o", "math.vyi").stderr
        for option, provider in (("--module-source", "math.vyx"), ("--interface", "math.vyi")):
            for call, warnings in (("42", 0), ("old(true,false)", 0), ("old(40,2)", 1)):
                (root / "caller.vyx").write_text(
                    f"use old = Math.sum@1.0.0; fn main()->i32 {{return {call};}}", encoding="utf8")
                messages = run("caller.vyx", option, provider).stderr
                assert messages.count("use add") == warnings, (call, messages)


if __name__ == "__main__":
    main()
