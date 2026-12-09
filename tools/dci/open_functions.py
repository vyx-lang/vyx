"""Close the concrete functions and record layouts requested by Vyx."""
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


CPP_TYPES = {
    "i32": "__INT32_TYPE__", "u32": "__UINT32_TYPE__",
    "i64": "__INT64_TYPE__", "u64": "__UINT64_TYPE__",
    "f32": "float", "f64": "double", "void": "void",
}
IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")


def valid_path(name):
    return all(IDENT.fullmatch(part) for part in name.split("."))


def scalar(name):
    return name in CPP_TYPES and name != "void"


@dataclass(frozen=True)
class Layout:
    key: str
    path: str
    args: tuple
    size: int
    alignment: int
    fields: tuple

    @classmethod
    def parse(cls, columns):
        _, key, path, args, size, align, fields = columns
        args = tuple(args.split(","))
        fields = tuple(tuple(f.split(":")) for f in fields.split(",") if f)
        if (not re.fullmatch(r"[A-Za-z0-9_]+", key) or not valid_path(path)
                or not all(map(scalar, args)) or not size.isdecimal() or not align.isdecimal()
                or any(len(f) != 3 or not IDENT.fullmatch(f[0]) or not scalar(f[1]) or not f[2].isascii()
                       or not f[2].isdecimal() for f in fields)):
            raise ValueError("invalid open DCI record request")
        return cls(key, path, args, int(size), int(align), fields)

    @property
    def alias(self):
        return "VyxRecord_" + self.key

    def cpp(self):
        record = self.alias
        instance = self.path.replace(".", "::") + "<" + ", ".join(CPP_TYPES[t] for t in self.args) + ">"
        lines = [f"using {record} = ::{instance};",
                 f"static_assert(__is_standard_layout({record}) && __is_trivially_copyable({record}));",
                 f"static_assert(sizeof({record}) == {self.size} && alignof({record}) == {self.alignment});"]
        for name, ty, offset in self.fields:
            lines += [f"static_assert(__builtin_offsetof({record}, {name}) == {offset});",
                      f"static_assert(__is_same(decltype({record}::{name}), {CPP_TYPES[ty]}));"]
        if self.fields:
            names = ", ".join("v" + str(i) for i in range(len(self.fields)))
            lines.append(f"static void check_{record}({record}& x) {{ auto& [{names}] = x; }}")
        else:
            lines.append(f"static_assert(__is_empty({record}));")
        return "\n".join(lines) + "\n"

    def rust(self):
        record = self.alias
        path = "producer::" + self.path.replace(".", "::")
        lines = [f"type {record} = {path}<{', '.join(self.args)}>;",
                 f"const _: () = assert!(core::mem::size_of::<{record}>() == {self.size});",
                 f"const _: () = assert!(core::mem::align_of::<{record}>() == {self.alignment});"]
        for name, _, offset in self.fields:
            lines.append(f"const _: () = assert!(core::mem::offset_of!({record}, {name}) == {offset});")
        pattern = ", ".join(name + ": _" for name, _, _ in self.fields)
        lines += [f"fn check_{record}(x: &{record}) {{",
                  f"    let {path} {{ {pattern} }} = *x;", "    fn copyable<T: Copy>() {}",
                  f"    copyable::<{record}>();"]
        for name, ty, _ in self.fields:
            lines.append(f"    let _: *const {ty} = &raw const x.{name};")
        return "\n".join([*lines, "}"]) + "\n"


@dataclass(frozen=True)
class Request:
    path: str
    symbol: str
    types: tuple
    params: tuple
    result: str

    @classmethod
    def parse(cls, columns):
        name, symbol, concrete, params, result = columns
        types = tuple(concrete.split(","))
        params = tuple(params.split(",")) if params else ()
        if (not valid_path(name) or not re.fullmatch(r"_Z[A-Za-z_0-9]+", symbol)
                or result not in CPP_TYPES or not all(map(scalar, types))
                or any(not scalar(t) and not re.fullmatch(r"&(?:mut:)?[A-Za-z0-9_]+", t) for t in params)):
            raise ValueError("invalid open DCI name or signature")
        return cls(name, symbol, types, params, result)


def read_requests(files):
    requests, layouts = {}, {}
    for path in files:
        for number, line in enumerate(Path(path).read_text(encoding="utf8").splitlines(), 1):
            columns = line.split("\t")
            if columns[0] == "@layout" and len(columns) == 7:
                item = Layout.parse(columns)
                table, key = layouts, item.key
            elif len(columns) == 5:
                item = Request.parse(columns)
                table, key = requests, item.symbol
            else:
                raise ValueError(f"{path}:{number}: malformed DCI request")
            if table.setdefault(key, item) != item:
                raise ValueError(f"conflicting open DCI bindings for {key}")
    return [requests[key] for key in sorted(requests)], dict(sorted(layouts.items()))


def param_info(params, layouts, *, cpp):
    spellings = []
    owners = []
    for ty in params:
        owner = None
        if ty.startswith("&"):
            mutable = ty.startswith("&mut:")
            key = ty[5:] if mutable else ty[1:]
            if key not in layouts:
                raise ValueError(f"missing layout for borrowed record {key}")
            owner = layouts[key]
            if cpp:
                spelling = owner.alias + ("&" if mutable else " const&")
            else:
                spelling = ("&mut " if mutable else "&") + owner.alias
        else:
            spelling = CPP_TYPES[ty] if cpp else ty
        spellings.append(spelling)
        owners.append(owner)
    return spellings, owners


def cpp_wrapper(req, layouts):
    params, owners = param_info(req.params, layouts, cpp=True)
    result = CPP_TYPES[req.result]
    signature = ", ".join(f"{t} a{i}" for i, t in enumerate(params))
    method = owners and owners[0] and req.path.rpartition(".")[0] == owners[0].path
    if method:
        const = "" if req.params[0].startswith("&mut:") else " const"
        member = req.path.rpartition(".")[2]
        target = f"{owners[0].alias}::{member}"
        proto = f"{result} ({owners[0].alias}::*)({', '.join(params[1:])}){const}"
        call = "(a0.*f)"
    else:
        target = "::" + req.path.replace(".", "::") + "<" + ", ".join(CPP_TYPES[t] for t in req.types) + ">"
        proto = f"{result} (*)({', '.join(params)})"
        call = "f"
    args = ", ".join(f"a{i}" for i in range(1 if method else 0, len(params)))
    return (f'extern "C" {result} {req.symbol}({signature}) noexcept {{\n'
            f'    using Signature = {proto};\n'
            f'    constexpr Signature f = static_cast<Signature>(&{target});\n'
            f'    return {call}({args});\n}}\n')


def rust_wrapper(req, layouts):
    params, owners = param_info(req.params, layouts, cpp=False)
    result = "()" if req.result == "void" else req.result
    signature = ", ".join(f"a{i}: {t}" for i, t in enumerate(params))
    args = ", ".join(f"a{i}" for i in range(len(params)))
    method = owners and owners[0] and req.path.rpartition(".")[0] == owners[0].path
    if method:
        target = owners[0].alias + "::" + req.path.rpartition(".")[2]
    else:
        target = "producer::" + req.path.replace(".", "::") + "::<" + ", ".join(req.types) + ">"
    return (f'#[unsafe(no_mangle)]\npub extern "C" fn {req.symbol}({signature}) -> {result} {{\n'
            f'    let f: fn({", ".join(params)}) -> {result} = {target};\n    f({args})\n}}\n')

def materialize(args):
    requests, layouts = read_requests(args.requests)
    provider = Path(args.provider).resolve(strict=True)
    output = Path(args.output).resolve()
    if output in {provider, *(Path(p).resolve() for p in args.requests)}:
        raise ValueError("output would overwrite an input")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        work = Path(folder)
        artifact = work / "artifact"
        if args.lang == "cpp":
            source = work / "bridge.cpp"
            source.write_text("".join(l.cpp() for l in layouts.values()) + "".join(cpp_wrapper(r, layouts) for r in requests), encoding="utf8")
            command = [args.compiler, "-std=c++20", "--target=" + args.target,
                       *args.compiler_arg, "-include", str(provider), "-c", str(source), "-o", str(artifact)]
        else:
            lib = work / "libproducer.rlib"
            compiler = [args.compiler, "--edition=2021", "--target", args.target, "-Cpanic=abort", *args.compiler_arg]
            subprocess.run([*compiler, "--crate-name", "vyx_dci_producer", "--crate-type=rlib",
                            str(provider), "-o", str(lib)], check=True)
            source = work / "bridge.rs"
            source.write_text("".join(l.rust() for l in layouts.values()) + "".join(rust_wrapper(r, layouts) for r in requests), encoding="utf8")
            command = [*compiler, "--crate-name", "vyx_dci_bridge", "--crate-type=staticlib",
                       "--print=native-static-libs", "--extern", "producer=" + str(lib), str(source), "-o", str(artifact)]
        subprocess.run(command, check=True)
        artifact.replace(output)
    return 0
