"""Exercise field projections and demand-driven lowering of versioned source modules."""
import argparse
from itertools import product
import subprocess
import tempfile
from pathlib import Path


def check_version_combinations(client, provider, executable, compile_source):
    provider.write_text('''@[version("2.0.0")] module Samples;
pub struct Sample { @[reflect] @[migrate("1.0.0","2.0.0","old")] pub value: i32 }
pub fn adjust(n: i32) -> i32 { return n + 1; }
@[variant("fast")] pub fn adjust(n: i32) -> i32 { return n + 10; }
''', encoding="utf8")
    checks = []
    for case, (field, reflected, selector, aliased) in enumerate(
            product(("old", "value"), (False, True), ("default", "fast"), (False, True)), 1):
        suffix = '@2.0.0["fast"]' if selector == "fast" else "@2.0.0"
        callee = selector + "_adjust" if aliased else "Samples.adjust" + suffix
        lookup = f'getType(item).field("{field}").borrow(&item)' if reflected else f"&item.{field}"
        expected = case + (10 if selector == "fast" else 1)
        checks.append(f'{{ let item = Sample {{ {field}: {case} }}; let r = {lookup}; '
                      f'if ({callee}(*r) != {expected}) {{ return {case}; }} }}')
    imports = ('use Samples; use default_adjust = Samples.adjust@2.0.0; '
               'use fast_adjust = Samples.adjust@2.0.0["fast"];')
    client.write_text(imports + "\nfn main() -> i32 {\n" + "\n".join(checks)
                      + "\nreturn 42; }", encoding="utf8")
    compile_source(client, "--module-source", provider, "--emit=exe", "-o", executable)
    observed = subprocess.run([executable]).returncode
    assert observed == 42, f"version/field/reflection combination {observed} failed"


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
        point = '''@[version("3.0.0")] module Model;
pub struct Point {
    @[migrate("1.0.0", "3.0.0", "x")]
    @[migrate("1.1.0", "3.0.0", "x")]
    @[migrate("2.0.0", "3.0.0", "horizontal")]
    pub left: i32
}
'''
        current.write_text(point, encoding="utf8")
        client.write_text("use Model; fn main() -> i32 { var p = Point { x: 1 }; "
                          "p.horizontal = 40; return p.x + p.left - 38; }", encoding="utf8")
        interface = root / "point.vyi"
        compile_source(current, "--emit=vyi", "-o", interface)
        producer_facts = compile_source(current, "--emit=effects")
        rows = [r.split("\t") for r in producer_facts.splitlines() if "\tmigrate\t" in r]
        assert len(rows) == 3 and all(r[1].endswith("::Point::left") for r in rows), rows
        assert {r[6] for r in rows} == {'"1.0.0","3.0.0","x"', '"1.1.0","3.0.0","x"',
                                        '"2.0.0","3.0.0","horizontal"'}, rows
        for option, provider in (("--interface", interface), ("--module-source", current)):
            assert compile_source(client, option, provider, "--emit=effects") == producer_facts
            compile_source(client, option, provider, "--emit=exe", "-o", exe)
            assert subprocess.run([exe]).returncode == 42
        current.write_text(point.replace("1.1.0", "1.0.0"), encoding="utf8")
        compile_source(client, "--module-source", current, error="duplicate field migration from version")

        current.write_text('''@[version("1.0.0")] module Hooks;
extern "C" { fn putchar(c: i32) -> i32; }
trait Meter { fn reading(&self) -> i32; }
struct Gauge { value: i32 }
impl Meter for Gauge { fn reading(&self) -> i32 { return self.value; } }
impl Gauge {
    fn drop(&mut self) -> void { putchar(68); }
    fn unreachable_method(&self) -> i32 { return 0; }
}
fn observe(x: &dyn Meter) -> i32 { return x.reading(); }
pub fn run() -> i32 { let g = Gauge { value: 42 }; return observe(&g); }
''', encoding="utf8")
        client.write_text("use Hooks; fn main() -> i32 { return run(); }", encoding="utf8")
        code = compile_source(client, "--module-source", current)
        assert "unreachable_method" not in code, code
        compile_source(client, "--module-source", current, "--emit=exe", "-o", exe)
        proc = subprocess.run([exe], capture_output=True)
        assert (proc.returncode, proc.stdout) == (42, b"D"), proc

        current.write_text('''@[version("1.0.0")] module Jobs;
trait Level { fn level(&self) -> i32; }
struct Wrapped<T> { value: T }
impl<T> Level for Wrapped<T> { fn level(&self) -> i32 { return 42; } }
pub fn drive<T>(x: T) -> i32 {
    let w = Wrapped { value: x }; let d: &dyn Level = &w; return d.level();
}
''', encoding="utf8")
        client.write_text("use Jobs; fn main() -> i32 { return drive(7); }", encoding="utf8")
        compile_source(client, "--module-source", current, "--emit=exe", "-o", exe)
        assert subprocess.run([exe]).returncode == 42

        # A historical spelling resolves to the selected function, preserving
        # its signature, symbol and reachability through source and interfaces.
        hooks = '''@[version("2.0.0")] module Bridge;
@[migrate("1.0.0","2.0.0",fromSig=fn compute(i32)->i32;, "use revised")] pub fn revised(x: i32) -> i32 { return x + 1; }
pub fn revised(x: bool) -> i32 { return 0; }
@[variant("fast")] @[migrate("1.0.0","2.0.0",fromSig=fn compute(i32)->i32;)] pub fn revised(x: i32) -> i32 { return x + 2; }
@[migrate("1.0.0","2.0.0")] pub fn same<T>(value: T) -> T { return value; }
@[migrate("1.0.0","2.0.0",fromSig=fn secret()->i32;)] fn hidden() -> i32 { return 9; }
'''
        current.write_text(hooks, encoding="utf8")
        hook_api = root / "hooks.vyi"
        compile_source(current, "--emit=vyi", "-o", hook_api)
        cases = [
            ("use Bridge;", "compute@1.0.0(41)"),
            ("use Bridge;", "same@1.0.0::<i32>(42)"),
            ('use Bridge;', 'compute@1.0.0["fast"](40)'),
            ('use saved = Bridge.compute@1.0.0["fast"];', "saved(40)"),
            ("use Bridge as b;", "b.compute@1.0.0(41)"),
            ("use Bridge;", "Bridge.compute@1.0.0(41)"),
            ("use saved = Bridge.compute@1.0.0;", "saved(41)"),
        ]
        for imports, expr in cases:
            client.write_text(f"module Client; {imports} fn main() -> i32 {{ return {expr}; }}", encoding="utf8")
            compile_source(client, "--module-source", current, "--emit=exe", "-o", exe)
            assert subprocess.run([exe]).returncode == 42
            imported = compile_source(client, "--interface", hook_api)
            assert ("same" if "same@" in expr else "revised") in imported, imported
        client.write_text("use Bridge; fn main() -> i32 { return compute@1.0.0(true); }", encoding="utf8")
        compile_source(client, "--module-source", current, error="expected i32")
        client.write_text("use saved = Bridge.compute@1.0.0; fn main() -> i32 { return 42; }", encoding="utf8")
        assert "revised" not in compile_source(client, "--module-source", current)
        wrapper = root / "wrapper.vyx"
        wrapper_api = root / "wrapper.vyi"
        wrapper.write_text('module Wrapper; use old = Bridge.compute@1.0.0["fast"]; '
                           'pub fn run<T>(tag: T) -> i32 { return old(40); }', encoding="utf8")
        compile_source(wrapper, "--interface", hook_api, "--emit=vyi", "-o", wrapper_api)
        assert 'Bridge.compute@1.0.0["fast"]' in wrapper_api.read_text(), wrapper_api.read_text()
        client.write_text('use Wrapper; fn main() -> i32 { return run(true); }', encoding="utf8")
        compile_source(client, "--module-source", current, "--interface", wrapper_api, "--emit=exe", "-o", exe)
        assert subprocess.run([exe]).returncode == 42
        client.write_text("use saved = Bridge.secret@1.0.0; fn main() -> i32 { return saved(); }", encoding="utf8")
        compile_source(client, "--module-source", current, error="no public declaration")
        previous.write_text('@[version("1.0.0")] module Bridge; pub fn compute(x: i32) -> i32 { return x; }', encoding="utf8")
        client.write_text("use Bridge; fn main() -> i32 { return compute@1.0.0(42); }", encoding="utf8")
        for providers in [(current, previous), (previous, current)]:
            compile_source(client, "--module-source", providers[0], "--module-source", providers[1], "--emit=exe", "-o", exe)
            assert subprocess.run([exe]).returncode == 42

        # The historical overload set may now lead to different current names.
        current.write_text(hooks + """
type Count = i32;
@[migrate("1.0.0","2.0.0",desc="flag case",fromSig=fn compute(bool)->Count;)]
pub fn revised_flag(flag: bool) -> Count { if (flag) { return 42; } return 0; }
@[migrate("1.0.0","2.0.0","friendly text")] pub fn unchanged() -> i32 { return 42; }
pub struct Cell { @[migrate("1.0.0","2.0.0","old",desc="renamed field")] pub current: i32 }
""", encoding="utf8")
        facts = compile_source(current, "--emit=effects")
        for value in ('fromSig=fn compute(i32)->i32;', 'desc="use revised"', 'desc="renamed field"'):
            assert value in facts, facts
        compile_source(current, "--emit=vyi", "-o", hook_api)
        published = hook_api.read_text()
        assert 'fromSig=fn compute(bool)->Count;' in published and "flag case" in published
        client.write_text("use old = Bridge.compute@1.0.0; use Bridge; fn main() -> i32 { "
                          "if (old(true) != 42 || unchanged@1.0.0() != 42) { return 1; } return old(41); }",
                          encoding="utf8")
        compile_source(client, "--module-source", current, "--emit=exe", "-o", exe)
        assert subprocess.run([exe]).returncode == 42
        assert "revised_flag" in compile_source(client, "--interface", hook_api)
        for signature in ("fn other(bool)->i32;", "fn other(i32)->bool;", "fn other(i32,i32)->i32;"):
            current.write_text(hooks.replace("fn compute(i32)->i32;", signature, 1), encoding="utf8")
            compile_source(current, "--emit=vyi", "-o", hook_api, error="fromSig does not match")
        current.write_text(hooks + """
@[migrate("1.0.0","2.0.0",fromSig=fn compute(i32)->i32;)] pub fn conflict(n:i32)->i32{return n;}
""", encoding="utf8")
        compile_source(current, "--emit=vyi", "-o", hook_api, error="ambiguous historical function migration")

        types = root / "types.vyx"
        types.write_text("module Shared; pub type Count = i32;", encoding="utf8")
        current.write_text(
            '@[version("2.0.0")] module Bridge; use Shared as S; '
            '@[migrate("1.0.0","2.0.0",fromSig=fn sum(S.Count,S.Count)->S.Count;)] '
            'pub fn combine(a:S.Count,b:S.Count)->S.Count { return a+b; }', encoding="utf8")
        client.write_text("use Bridge; fn main()->i32 { return sum@1.0.0(20,22); }", encoding="utf8")
        compile_source(client, "--module-source", current, "--module-source", types, "--emit=exe", "-o", exe)
        assert subprocess.run([exe]).returncode == 42
        compile_source(current, "--module-source", types, "--emit=vyi", "-o", hook_api)
        assert "combine" in compile_source(client, "--interface", hook_api, "--module-source", types)

        # A dead definition can reference an optional native library. Its
        # declaration is valid, and a complete executable has no use for it.
        program = '''module App;
extern "C" { fn vyx_missing_optional_library() -> i32; }
fn optional<T>(x: T) -> i32 { return vyx_missing_optional_library(); }
fn plugin() -> i32 { return optional(1); }
fn main() -> i32 { return 42; }
'''
        client.write_text(program, encoding="utf8")
        compile_source(client, "--emit=exe", "-o", exe)
        assert subprocess.run([exe]).returncode == 42
        for root_attr in ("pub ", "@[retain] ", "@[reflect] "):
            client.write_text(program.replace("fn plugin", root_attr + "fn plugin"), encoding="utf8")
            compile_source(client, "--emit=exe", "-o", exe, error="vyx_missing_optional_library")
        check_version_combinations(client, current, exe, compile_source)


if __name__ == "__main__":
    main()
