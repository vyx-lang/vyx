"""Exercise declaration schemas through the normal compiler driver."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    compiler = parser.parse_args().compiler.resolve()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        schema = root / "api.attr"
        base = root / "base.attr"
        source = root / "client.vyx"
        schema_text = """
attribute test.note {
    version: 2;
    targets: [function];
    extends: [test.base];
    arguments { mode: enum("fast", "slow"); scale: f32 = 0.5; }
    consequence: record;
}
"""
        base_text = """
attribute test.base {
    version: 1;
    targets: [declaration];
    arguments { weight: u8 = 7; }
    consequence: record;
}
"""
        schema.write_text(schema_text, encoding="utf8")
        base.write_text(base_text, encoding="utf8")

        def run(source_text, error=None):
            source.write_text(source_text, encoding="utf8")
            command = [compiler, "--attr", schema, "--attr", base, source, "--emit=effects"]
            result = subprocess.run(command, capture_output=True, text=True, cwd=root)
            if error is None:
                if result.returncode:
                    raise AssertionError(result.stderr)
                return result.stdout
            if result.returncode == 0 or error not in result.stderr:
                raise AssertionError((command, error, result.returncode, result.stderr))

        def annotated(arguments):
            return f'@[test.note({arguments})] fn f() -> i32 {{ return 42; }}'

        first = run(annotated('mode="fast"'))
        assert 'test.note' in first and 'weight=7,mode="fast"' in first, first
        assert first == run(annotated('scale=5e-1, mode="fast", weight=7'))
        run(annotated('mode="other"'), "invalid attribute enum value")
        run(annotated('weight=256, mode="fast"'), "integer literal out of range")
        run(annotated('weight=2'), "missing required attribute argument")
        run(annotated('mode="fast", mode="slow"'), "duplicate attribute argument")
        run(annotated('other=9'), "unknown attribute argument")
        run('@[test.note(mode="fast")] struct Data { value: i32 }', "attribute target mismatch")
        run('@[retain] @[retain] fn f() -> i32 { return 1; }', "duplicate attribute on declaration")
        (root / "dependency.vyi").write_text("module lib.dep; fn two() -> i32;", encoding="utf8")
        implementations = [
            "impl Value for Left { @[record] fn get(&self) -> i32 { return 1; } }",
            "impl Value for Right { @[record] fn get(&self) -> i32 { return 2; } }",
            "impl<T> Box<T> { @[record] fn get(&self) -> i32 { return 3; } }",
            "impl<T> Cell<T> { @[record] fn get(&self) -> i32 { return 4; } }",
        ]
        declarations = ("module impls; struct Left {} struct Right {} "
                        "struct Box<T> { x: T } struct Cell<T> { x: T } "
                        "trait Value { fn get(&self) -> i32; } ")
        facts = run(declarations + " ".join(implementations))
        subjects = [row.split("\t")[1] for row in facts.splitlines() if row.startswith("F\t")]
        assert len(set(subjects)) == len(implementations), subjects
        assert facts == run(declarations + " ".join(reversed(implementations)))
        arrays = run("@[record] fn count(xs: [i32; 2]) -> i32 { return 2; } "
                     "@[record] fn count(xs: [i32; 3]) -> i32 { return 3; }")
        assert len({r.split("\t")[1] for r in arrays.splitlines() if r.startswith("F\t")}) == 2, arrays
        generic = """module model;
@[record] pub struct Box<T> { pub value: T }
@[record] pub fn read<T>(box: Box<T>) -> T { return box.value; }
"""
        client = """fn main() -> i32 {
    let one = read(Box::<i32>{value:20});
    let two = read(Box::<u8>{value:2u8});
    return one + read(Box::<i32>{value:20}) + (two as i32);
}"""
        local = run(generic + client)
        instances = [row for row in local.splitlines() if row.startswith("I\t")]
        assert len(instances) == len(set(instances)) == 4, local
        assert sum(row.startswith("I\tmodel::Box\t") for row in instances) == 2, instances
        source.write_text(generic, encoding="utf8")
        subprocess.run([compiler, source, "--emit=vyi", "-o", root / "model.vyi"], cwd=root, check=True)
        assert run("module caller; use model; " + client) == local
        producer = """@[record] module lib.api;
@[record] use lib.dep as dep;
@[record] pub struct First { @[reflect] value: i32 }
@[reflect] pub struct Second { @[reflect] value: i32 }
@[test.note(mode="fast")] pub fn f(x: i32) -> i32 { return x; }
"""
        facts = run(producer)
        header, target, *entries = facts.splitlines()
        assert header == "VYX-EFFECT-FACTS\t2", header
        tag, triple, mangling, width, unwind = target.split("\t")
        assert tag == "T" and triple and mangling == "itanium" and width in ("32", "64") and not unwind
        assert entries and all(row.split("\t")[7] == "lib.api" for row in entries), entries
        assert "lib.api::use::dep\tuse" in facts, facts
        deps = subprocess.run([compiler, source, "--attr", schema, "--attr", base, "--emit=deps"],
                              cwd=root, capture_output=True, text=True, check=True).stdout
        assert "use lib.dep" in deps, deps
        assert "lib.api::First::value" in facts and "lib.api::Second::value" in facts, facts
        interface = root / "moved-api.vyi"
        subprocess.run([compiler, "--attr", schema, "--attr", base, source, "--emit=vyi", "-o", interface],
                       cwd=root, check=True, capture_output=True)
        client = "module client; use lib.api; fn main() -> i32 { return f(42); }"
        assert run(client) == facts
        headers = '@[version("2.0.0")] @[variant("nightly")] module lib.tagged; '
        tagged = run(headers + "pub fn ping() -> i32 { return 42; }")
        assert '\tmodule\tversion\t1\tversion\t"2.0.0"' in tagged, tagged
        assert '\tmodule\tvariant\t1\tvariant\t"nightly"' in tagged, tagged
        part = root / "part.vyx"
        part.write_text(headers + "fn helper() -> i32 { return 1; }", encoding="utf8")
        subprocess.run([compiler, source, part, "--emit=vyi", "-o", root / "tagged.vyi"], cwd=root, check=True)
        assert run('module client; use lib.tagged; fn main() -> i32 { return ping@2.0.0["nightly"](); }') == tagged
        version = root / "version.vyx"
        version.write_text('''@[version("1.0.0")] module Archive;
@[retain] fn saved() -> i32 { return helper(); }
@[reflect] fn registered() -> i32 { return helper(); }
fn helper() -> i32 { return 42; }
fn unused() -> i32 { return 2; }
''', encoding="utf8")
        source.write_text("module client; use Archive; fn main() -> i32 { return 0; }", encoding="utf8")
        code = subprocess.run([compiler, source, "--module-source", version], cwd=root, capture_output=True,
                              text=True, check=True).stdout
        assert all(name in code for name in ("saved", "registered", "helper")), code
        assert "unused" not in code, code
        base.write_text(base_text.replace("weight: u8 = 7", "weight: u8 = 8"), encoding="utf8")
        run(client, "attribute schema mismatch with producer interface")
        base.write_text(base_text.replace("arguments {", "extends: [test.note]; arguments {"), encoding="utf8")
        run(annotated('mode="fast"'), "attribute inheritance cycle")
        base.write_text(base_text.replace("weight: u8 = 7", "weight: u8 = -2"), encoding="utf8")
        run(annotated('mode="fast"'), "negative unsigned literal")
        base.write_text(base_text.replace("test.base", "test.absent"), encoding="utf8")
        run(annotated('mode="fast"'), "unknown base attribute schema")
        base.write_text(base_text.replace("weight: u8 = 7", 'mode: string = "slow"'), encoding="utf8")
        run(annotated('mode="fast"'), "conflicting inherited attribute parameter")


if __name__ == "__main__":
    main()
