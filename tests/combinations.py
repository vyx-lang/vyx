"""Generate and run reproducible Vyx client programs. See --help for replay options."""
import argparse
import json
import os
from pathlib import Path
import random
import secrets
import shutil
import subprocess
import tempfile


SUPPORT = """
extern "C" { fn putchar(c: i32) -> i32; }
struct Wrap<T> { item: T }
class ClassWrap<T> { item: T; }
class Cache<Tag> { static var text: String = String::new(); }
static var caption: &str = "";
fn replace_cache<Tag>(value: String) -> void { Cache<Tag>::text = value; }
enum Layer<T> { Item(T), Tagged(i32, T) }
fn unwrap_layer<T>(layer: Layer<T>) -> T {
    return match layer { case Layer::Item(v) => v, case Layer::Tagged(_, v) => v, };
}
fn identity<T>(x: T) -> T { return x; }
fn bundle<Ts...>(xs: Ts...) -> (Ts...) { return (xs...); }
trait Measured { fn size(&self) -> i32; }
derive(Clone, Eq, Hashable, Display)
struct Label { text: String }
derive(Clone, Eq, Hashable, Display)
enum Stored<T> { Plain(T), Tagged(i32, T) }
impl Measured for Label { fn size(&self) -> i32 { return str_len(&self.text); } }
fn dynamic_size(x: &dyn Measured) -> i32 { return x.size(); }
fn static_size<T>(x: T) -> i32 where T: Measured { return x.size(); }

struct Views<'a,'b> { keep: &'a str, change: &'b str }
impl<'a,'b> Views<'a,'b> {
    fn kept(&self) -> &'a str { return self.keep; }
    fn set(&mut self, value: &'b str) -> void { self.change = value; }
}
struct Envelope<'a,'b> { views: Views<'a,'b>, other: &'b str }
fn keep_view<'a,'b>(v: &Views<'a,'b>) -> &'a str { return v.keep; }
fn set_view<'a,'b>(dst: &mut Views<'a,'b>, value: &'b str, depth: i32) -> void {
    if (depth > 0) { set_view(dst, value, depth - 1); } else { dst.set(value); }
}
trait Writer { fn put<'a,'b>(&self, dst: &mut Views<'a,'b>, value: &'b str) -> void; }
struct Setter {}
impl Writer for Setter {
    fn put<'a,'b>(&self, dst: &mut Views<'a,'b>, value: &'b str) -> void { dst.set(value); }
}
"""


def comptime_method_case(seed):
    # Cycle through the receiver, argument and dispatch combinations in 64 consecutive seeds.
    receiver_type = "u8" if seed & 1 else "i32"
    argument_type = "u8" if seed & 2 else "i32"
    member = f"read::<{argument_type}>" if seed & 4 else "read"
    argument = f"1{argument_type}"
    if seed & 8:
        argument = "delta: " + argument
    initial = f"Probe {{ value: 0{receiver_type} }}"
    place, initializer = ("cells[0]", f"var cells = [{initial}];") if seed & 16 else ("cell", f"var cell = {initial};")
    guarded = bool(seed & 32)
    if guarded:
        operation = f"let view: &mut dyn ProbeWrite = &mut {place}; view.install(40);"
    else:
        operation = f"{place}.set(40{receiver_type});"
    return f"""
trait ProbeNumber {{}}
impl ProbeNumber for u8 {{}}
impl ProbeNumber for i32 {{}}
struct Probe<T> {{ value: T }}
trait ProbeWrite {{ fn install(&mut self, x:i32) -> void; }}
impl<T> ProbeWrite for Probe<T> where T:ProbeNumber {{
    fn install(&mut self, x:i32) -> void {{ self.value = x as T; }}
}}
struct ProbeGuard<'a> {{ value: &'a i32 }}
impl ProbeGuard {{
    fn drop(&mut self) -> void {{ let checked = 1 / (*self.value - 39); }}
}}
const PROBE_SHIFT = 1;
impl<T> Probe<T> {{
    fn set(&mut self, x:T) -> void {{ self.value = x; }}
    fn read<U>(&self, delta:U, shift:i32=PROBE_SHIFT) -> i32 where U:ProbeNumber {{
        return self.value as i32 + delta as i32 + shift;
    }}
}}
fn method_probe() -> i32 {{
    let PROBE_SHIFT = 25;
    {initializer}
    {operation}
    let observed = {place}.value as i32;
    let guard = ProbeGuard {{ value: &observed }};
    return {place}.{member}({argument});
}}
static_assert(method_probe() == 42);
"""


def text_reborrow_case(seed):
    # Every twenty consecutive seeds cover all owner/view combinations.
    references = ("&mut s", "s.as_mut_str()", "&mut s[1..]", "s.slice_mut(1, 9)")
    views = ("r", "(r)", "pass_text(r)", "r |> pass_text()", "r[1..]")
    i = seed % len(references)
    j = seed // len(references) % len(views)
    prefix = "x" if i >= 2 else ""
    expected = "界🌱" if views[j] == "r[1..]" else "a界🌱"
    return f"""
fn pass_text<'a>(s: &'a str) -> &'a str {{ return s; }}
struct TextPair<'a, 'b> {{ first: &'a mut String, second: &'b mut String }}
fn text_probe() -> bool {{
    var s = String::from("{prefix}a界🌱");
    let r = {references[i]};
    let view: &str = {views[j]};
    let valid = view == "{expected}" && view.char_count() == {len(expected)};
    str_make_ascii_uppercase(r);
    return valid && s == "{prefix}A界🌱";
}}
static_assert(text_probe());
"""


def expression_case(seed):
    # A separate generator keeps the original sequence of container cases
    # reproducible. All intermediates fit in i32 and every shift is positive.
    rng = random.Random(f"expr-{seed}")
    x = rng.randint(512, 1023)
    a, b, c, d = (rng.randint(1, 15) for _ in range(4))
    shift, back = rng.randint(1, 5), rng.randint(1, 3)
    mask, toggle, bits = (rng.randint(1, 4095) for _ in range(3))
    base = x - a - (b * c) + d
    shifted = (base << shift) >> back
    expected = ((shifted & mask) ^ toggle) | bits
    return f"""
fn expression_probe(x: i32) -> i32 {{
    return x - {a} - {b} * {c} + {d} << {shift} >> {back} & {mask} ^ {toggle} | {bits};
}}
static_assert(expression_probe({x}) == {expected});
""", f"expression_probe({x}) != {expected}"


def generate(seed, steps):
    rng = random.Random(seed)
    fixture = Path(__file__).with_name("container_foundation.vyx").read_text(encoding="utf-8")
    library, marker, _ = fixture.partition("fn main()")
    if not marker:
        raise ValueError("container fixture has no main entry point")
    probe, mismatch = expression_case(seed)
    lines = [library, SUPPORT, probe, comptime_method_case(seed), text_reborrow_case(seed),
             "fn retained<'a,'b>(x: &'a str, y: &'b str, writer: &dyn Writer) -> &'a str {",
             '    var d = Views { keep: x, change: y };',
             '    let callback = set_view;']
    vector = []
    entries = {}
    cache = {"i32": "", "bool": ""}
    mutations = []
    checks = 0

    def emit(line):
        lines.append("    " + line)

    def check(condition):
        nonlocal checks
        checks += 1
        emit(f"if ({condition}) {{ return {1 + (checks - 1) % 120}; }} // check {checks}")

    def literal():
        return "".join(rng.choices(["a", "b", "9", "界", "é"], k=rng.randrange(12)))

    def observe(name, value):
        data = value.encode()
        check(f"str_len(&{name}) != {len(data)}")
        for pos, byte in enumerate(data):
            check(f"str_byte(&{name}, {pos}) != {byte}")

    for _ in range(rng.randint(1, 5)):
        emit(rng.choice(("d.set(y);", "set_view(&mut d, y, 2);",
                         "callback(&mut d, y, 1);", "writer.put(&mut d, y);")))
    before_envelope = len(lines)
    emit("let env = Envelope {views:d, other:y};")
    emit("let reader = keep_view;")
    before_return = len(lines)
    emit(rng.choice(("return env.views.kept();", "return reader(&env.views);",
                     "return keep_view(&env.views);",
                     "return Views {keep:env.views.keep, change:y}.kept();")))
    # A return inserted before the original tail makes it unreachable, so
    # statement validation would fail before MIR lifetime checking runs.
    mutations.append((slice(before_envelope, len(lines)), "return d.change;", "declared lifetime"))
    mutations.append((slice(before_return, len(lines)), "return env.other;", "declared lifetime"))
    lines.extend(["}", "fn main() -> i32 {", "    let setter = Setter {};"])
    check("method_probe() != 42")
    check("!text_probe()")
    check(mismatch)
    # Hold a shared text view through an exclusive aggregate. The paired
    # mutation writes to the borrowed member while its view is still live.
    shapes = (
        ("(&mut a, &mut b)", "p.0", "p.1"),
        ("[&mut a, &mut b]", "p[0]", "p[1]"),
        ("((&mut a, 1), (&mut b, 2))", "p.0.0", "p.1.0"),
        ("TextPair {first: &mut a, second: &mut b}", "p.first", "p.second"),
    )
    shape, left, right = shapes[seed % len(shapes)]
    views = (left, f"{left}.as_str()", f"pass_text({left})", f"{left}.pass_text()", f"&{left}[..]")
    emit("{")
    emit('var a = String::from("a界"); var b = String::from("b");')
    emit(f"var holder = {shape}; let p = &mut holder;")
    emit(f"let snapshot: &str = {views[seed // len(shapes) % len(views)]};")
    mutations.append((len(lines), f"{left}.clear();", "borrow"))
    emit(f"{right}.push('c');")
    check('snapshot != "a界"')
    emit(f"{left}.push('d');")
    check('a != "a界d" || b != "bc"')
    emit("}")
    emit("var v = Vec<String>::create();")
    emit("var d = Dict<Id, String>::create();")
    for n in range(steps):
        emit("{")
        if vector and rng.randrange(3) == 0:
            value = vector.pop()
            emit("var s = v.pop();")
        else:
            value = literal()
            emit(f'var s = String::from("{value}");')

        # Compose nested owner types, then unwind in reverse through real moves.
        expr = "s"
        ty = "String"
        wrappers = []
        for i in range(rng.randrange(1, 6)):
            kind = rng.choice(["record", "class", "enum", "pack", "array", "identity", "heap", "closure"])
            name = f"layer{i}"
            if kind in ("record", "class"):
                wrapper = "Wrap" if kind == "record" else "ClassWrap"
                emit(f"let {name} = {wrapper} {{ item: {expr} }};")
                ty = f"{wrapper}<{ty}>"
            elif kind == "enum":
                variant = rng.choice([f"Item({expr})", f"Tagged({i}, {expr})"])
                emit(f"let {name} = Layer::{variant};")
                ty = f"Layer<{ty}>"
            elif kind == "pack":
                emit(f"let {name} = bundle({n}, {expr}, true);")
                ty = f"(i32, {ty}, bool)"
            elif kind == "array":
                emit(f"let {name} = [{expr}];")
                ty = f"[{ty}; 1]"
            elif kind == "heap":
                # Move payload out of raw storage before freeing it via libc.
                emit(f"let {name} = malloc(sizeof::<{ty}>()) as *{ty};")
                emit(f"ptr_write({name}, {expr});")
                ty = f"*{ty}"
            elif kind == "closure":
                emit(f"let take{i} = [](x: {ty}) -> {ty} {{ return x; }};")
                emit(f"let {name} = take{i}({expr});")
            else:
                emit(f"let {name} = identity({expr});")
            wrappers.append(kind)
            expr = name
        for i, kind in reversed(list(enumerate(wrappers))):
            name = f"out{i}"
            if kind == "enum":
                emit(f"let {name} = unwrap_layer({expr});")
            elif kind == "heap":
                emit(f"let {name} = ptr_read({expr});")
                emit(f"free({expr} as rawptr);")
            else:
                suffix = {"record": ".item", "class": ".item", "pack": ".1", "array": "[0]"}.get(kind, "")
                emit(f"let {name} = {expr}{suffix};")
            expr = name
        emit(f"var text = {expr};")
        mutations.append((len(lines), f"identity({expr});", "moved"))
        mutations.append((len(lines), "let view = &text; identity(text); str_len(view);", "borrow"))
        tail = literal()
        emit(f'text.push_str("{tail}");')
        value += tail
        observe("text", value)
        emit(f'let kept = retained(&text, "{tail}", &setter);')
        check(f"str_len(kept) != {len(value.encode())}")
        emit("let label = Label { text: text.clone() };")
        variant = rng.choice(["Plain(label.clone())", f"Tagged({n}, label.clone())"])
        emit(f"let stored = Stored::{variant};")
        emit("let replica = stored.clone();")
        check("!replica.eq(&stored)")
        check("replica.hash() != stored.hash()")
        expected = (f"Stored::Plain(Label {{text: {value}}})" if variant.startswith("Plain")
                    else f"Stored::Tagged({n}, Label {{text: {value}}})")
        emit("let rendered = replica.display();")
        observe("rendered", expected)
        mutations.append((len(lines), "static_size(Wrap { item: label });", "does not implement"))
        dispatch = rng.choice(["dynamic_size(&label)", "static_size(label)"])
        check(f"{dispatch} != {len(value.encode())}")
        key = rng.randrange(max(6, steps // 3))
        emit(f"d.insert(Id {{ id: {key} }}, text.clone());")
        entries[key] = value
        tag = rng.choice(list(cache))
        other_tag = "i32" if tag == "bool" else "bool"
        target = f"Cache<{tag}>::text"
        emit(f'caption = "{tail}";')
        check(f"str_len(caption) != {len(tail.encode())}")
        mutations.append((len(lines), "caption = &text;", "static borrow"))
        emit(f"let prior = &Cache<{other_tag}>::text;")
        mutations.append((len(lines), f"replace_cache::<{other_tag}>(String::new());", "borrowed static"))
        if rng.randrange(2):
            emit(f"replace_cache::<{tag}>(text.clone());")
            emit("v.push(text);")
        else:
            emit(f"replace_cache::<{tag}>(text);")
            emit(f"v.push({target}.clone());")
        check(f"str_len(prior) != {len(cache[other_tag].encode())}")
        cache[tag] = value
        mutations.append((len(lines), "str_len(&text);", "moved"))
        vector.append(value)
        if rng.randrange(2) == 0:
            emit("let extra = v.pop(); v.push(extra.clone()); v.push(extra);")
            vector.append(value)
        check(f"v.len != {len(vector)}")
        check(f"d.entries.len != {len(entries)}")
        emit("}")

    for tag, value in cache.items():
        observe(f"Cache<{tag}>::text", value)
    for key, value in reversed(list(entries.items())):
        emit("{ let entry = d.entries.pop();")
        check(f"entry.key.id != {key}")
        emit("let content = entry.value;")
        observe("content", value)
        emit("}")
    for value in reversed(vector):
        emit("{ let content = v.pop();")
        observe("content", value)
        emit("}")
    lines.extend(["    putchar(75); return 0;", "}", ""])
    positive = "\n".join(lines)
    position, statement, diagnostic = rng.choice(mutations)
    target = position if isinstance(position, slice) else slice(position, position)
    lines[target] = ["    " + statement]
    return positive, "\n".join(lines), diagnostic


def run_case(folder, compiler, positive, negative, diagnostic, timeout, compiler_args):
    exe = folder / ("client.exe" if os.name == "nt" else "client")
    source = folder / "client.vyx"
    invalid = folder / "invalid.vyx"
    source.write_text(positive, encoding="utf-8")
    invalid.write_text(negative, encoding="utf-8")
    if compiler is None:
        return
    commands = [
        ([compiler, source, *compiler_args, "--emit=exe", "-o", exe], "compile"),
        ([exe], "run"),
        ([compiler, invalid, *compiler_args, "--emit=mlir", "-o", folder / "invalid.mlir"], "reject"),
    ]
    for cmd, phase in commands:
        result = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=timeout)
        (folder / (phase + ".stdout")).write_bytes(result.stdout)
        (folder / (phase + ".stderr")).write_bytes(result.stderr)
        if phase == "reject":
            good = result.returncode == 1 and diagnostic.encode() in result.stderr
        else:
            good = result.returncode == 0 and (phase != "run" or result.stdout == b"K")
        if not good:
            raise ValueError(f"{phase} returned {result.returncode}; stdout={result.stdout[-300:]!r}, "
                             f"stderr={result.stderr[-500:]!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--compiler", type=Path, help="path to the native Vyx compiler")
    mode.add_argument("--generate-only", action="store_true", help="save sources without compiling")
    parser.add_argument("--seed", type=int, help="first seed; default: random 63-bit integer")
    parser.add_argument("--cases", type=int, default=8, help="number of consecutive seeds")
    parser.add_argument("--steps", type=int, default=12, help="container operations per seed")
    parser.add_argument("--timeout", type=int, default=60, help="seconds per subprocess")
    parser.add_argument("--mir-opt", type=int, choices=range(4))
    parser.add_argument("--llvm-opt", type=int, choices=range(4))
    parser.add_argument("--out", type=Path, default=Path("combination-results"),
                        help="parent for failure artifacts and generate-only output")
    args = parser.parse_args()
    if min(args.cases, args.steps, args.timeout) < 1:
        parser.error("cases, steps and timeout must be positive")
    compiler = args.compiler.resolve() if args.compiler else None
    compiler_args = [f"--{name}={value}" for name, value in
                     (("mir-opt", args.mir_opt), ("llvm-opt", args.llvm_opt)) if value is not None]
    if compiler and not compiler.is_file():
        parser.error(f"compiler missing: {compiler}")
    first = args.seed if args.seed is not None else secrets.randbits(63)
    print(f"seed={first} cases={args.cases} steps={args.steps}", flush=True)
    args.out.mkdir(parents=True, exist_ok=True)
    for seed in range(first, first + args.cases):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            positive, negative, diagnostic = generate(seed, args.steps)
            error = None
            try:
                run_case(folder, compiler, positive, negative, diagnostic, args.timeout, compiler_args)
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                error = str(exc)
            if args.generate_only or error is not None:
                dest = Path(tempfile.mkdtemp(prefix=f"seed-{seed}-", dir=args.out))
                shutil.copytree(folder, dest, dirs_exist_ok=True)
                meta = dict(seed=seed, steps=args.steps, compiler=str(compiler) if compiler else None, error=error,
                            compiler_args=compiler_args, expected_stdout="K", expected_exit=0, expected_diagnostic=diagnostic)
                (dest / "case.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
                print(dest.resolve(), flush=True)
            if error is not None:
                replay = [f"--seed {seed}", "--cases 1", f"--steps {args.steps}", f"--timeout {args.timeout}", *compiler_args]
                parser.exit(1, f"{error}\nReplay with {' '.join(replay)}\n")
    print(f"{'Generated' if args.generate_only else 'Passed'} {args.cases} program pairs.")


if __name__ == "__main__":
    main()

