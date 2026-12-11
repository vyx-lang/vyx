"""Close the concrete functions and record layouts requested by Vyx."""
from graphlib import CycleError, TopologicalSorter
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from .stub_backend import ConsumerRecord, render_consumer_records
else:
    from stub_backend import ConsumerRecord, render_consumer_records

CPP_TYPES = {
    "bool": "bool", "i8": "__INT8_TYPE__", "u8": "__UINT8_TYPE__",
    "i16": "__INT16_TYPE__", "u16": "__UINT16_TYPE__",
    "i32": "__INT32_TYPE__", "u32": "__UINT32_TYPE__",
    "i64": "__INT64_TYPE__", "u64": "__UINT64_TYPE__",
    "isize": "__INTPTR_TYPE__", "usize": "__UINTPTR_TYPE__", "rawptr": "void*",
    "f32": "float", "f64": "double", "void": "void",
}
IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")


def valid_path(name):
    return all(IDENT.fullmatch(part) for part in name.split("."))


def record_value(name):
    return bool(re.fullmatch(r"val:[A-Za-z0-9_]+", name))


def scalar(name):
    return name in CPP_TYPES and name != "void"


def storage_parts(ty):
    """Return outer array dimensions and the underlying ABI type."""
    dimensions = []
    while ty.startswith("array:"):
        _, size, ty = ty.split(":", 2)
        if not re.fullmatch(r"[1-9][0-9]{0,9}", size) or int(size) > 2**31 - 1:
            raise ValueError("invalid open DCI array length")
        dimensions.append(int(size))
    return dimensions, ty


def field_type(ty):
    _, element = storage_parts(ty)
    return scalar(element) or record_value(element)


def storage_type(ty, layouts, *, cpp):
    dimensions, element = storage_parts(ty)
    result = value_type(element, layouts, cpp=cpp)
    if cpp:
        return result + "".join(f"[{size}]" for size in dimensions)
    for size in reversed(dimensions):
        result = f"[{result}; {size}]"
    return result


@dataclass(frozen=True)
class Layout:
    key: str
    path: str
    args: tuple
    size: int
    alignment: int
    fields: tuple
    packing: int = 0
    minimum_alignment: int = 1

    @classmethod
    def parse(cls, columns):
        if columns[0] == "record":
            _, alias, size, align, fields, *options = columns
            path, args = "", ""
            if not alias.startswith("VyxRecord_"):
                raise ValueError("invalid consumer-defined record name")
            key = alias.removeprefix("VyxRecord_")
            pack, minimum = (0, 1) if not options else map(int, options)
        else:
            _, key, path, args, size, align, fields = columns
            pack, minimum = 0, 1
        args = tuple(args.split(",")) if args else ()
        parsed = []
        for entry in fields.split(",") if fields else ():
            name, _, remainder = entry.partition(":")
            spelling, _, offset = remainder.rpartition(":")
            parsed.append((name, spelling, offset))
        fields = tuple(parsed)
        if (not re.fullmatch(r"[A-Za-z0-9_]+", key) or (path and not valid_path(path))
                or (not path and not fields) or (columns[0] == "@layout" and not path)
                or pack < 0 or pack & (pack - 1) or minimum < 1 or minimum & (minimum - 1)
                or not all(scalar(t) or record_value(t) for t in args) or not size.isdecimal() or not align.isdecimal()
                or any(not IDENT.fullmatch(name) or not field_type(ty)
                       or not offset.isascii() or not offset.isdecimal() for name, ty, offset in fields)):
            raise ValueError("invalid open DCI record request")
        return cls(key, path, args, int(size), int(align), fields, pack, minimum)

    @property
    def alias(self):
        return "VyxRecord_" + self.key

    def consumer_source(self, layouts, *, cpp):
        aliases, fields = [], []
        for index, (name, ty, offset) in enumerate(self.fields):
            spelled = storage_type(ty, layouts, cpp=cpp)
            if cpp and ty.startswith("array:"):
                alias = f"{self.alias}_field_{index}"
                aliases.append(f"using {alias} = {spelled};\n")
                spelled = alias
            fields.append((name, spelled, int(offset)))
        record = ConsumerRecord(self.alias, self.size, self.alignment, tuple(fields), self.packing, self.minimum_alignment)
        return "".join(aliases) + render_consumer_records("cpp" if cpp else "rust", (record,), ())

    def cpp(self, layouts):
        if not self.path:
            return self.consumer_source(layouts, cpp=True)
        record = self.alias
        instance = self.path.replace(".", "::")
        if self.args:
            instance += "<" + ", ".join(value_type(t, layouts, cpp=True) for t in self.args) + ">"
        lines = [f"using {record} = ::{instance};",
                 f"static_assert(__is_standard_layout({record}) && __is_trivially_copyable({record}));",
                 f"static_assert(sizeof({record}) == {self.size} && alignof({record}) == {self.alignment});"]
        for name, ty, offset in self.fields:
            lines += [f"static_assert(__builtin_offsetof({record}, {name}) == {offset});",
                      f"static_assert(__is_same(decltype({record}::{name}), {storage_type(ty, layouts, cpp=True)}));"]
        if self.fields:
            names = ", ".join("v" + str(i) for i in range(len(self.fields)))
            lines.append(f"static void check_{record}({record}& x) {{ auto& [{names}] = x; }}")
        else:
            lines.append(f"static_assert(__is_empty({record}));")
        return "\n".join(lines) + "\n"

    def rust(self, layouts):
        if not self.path:
            return self.consumer_source(layouts, cpp=False)
        record = self.alias
        path = "producer::" + self.path.replace(".", "::")
        instance = path
        if self.args:
            instance += f"<{', '.join(value_type(t, layouts, cpp=False) for t in self.args)}>"
        lines = [f"type {record} = {instance};",
                 f"const _: () = assert!(core::mem::size_of::<{record}>() == {self.size});",
                 f"const _: () = assert!(core::mem::align_of::<{record}>() == {self.alignment});"]
        for name, _, offset in self.fields:
            lines.append(f"const _: () = assert!(core::mem::offset_of!({record}, {name}) == {offset});")
        pattern = ", ".join(name + ": _" for name, _, _ in self.fields)
        lines += [f"fn check_{record}(x: &{record}) {{",
                  f"    let {path} {{ {pattern} }} = *x;", "    fn copyable<T: Copy>() {}",
                  f"    copyable::<{record}>();"]
        for name, ty, _ in self.fields:
            lines.append(f"    let _: *const {storage_type(ty, layouts, cpp=False)} = &raw const x.{name};")
        return "\n".join([*lines, "}"]) + "\n"


@dataclass(frozen=True)
class Request:
    path: str
    symbol: str
    types: tuple
    params: tuple
    result: str
    member: bool = False

    @classmethod
    def parse(cls, columns):
        name, symbol, concrete, params, result, *kind = columns
        if kind and kind != ["member"]:
            raise ValueError("invalid open DCI request kind")
        types = tuple(concrete.split(",")) if concrete else ()
        params = tuple(params.split(",")) if params else ()
        if (not valid_path(name) or not re.fullmatch(r"_Z[A-Za-z_0-9]+", symbol)
                or (result not in CPP_TYPES and not record_value(result))
                or any(not scalar(t) and not record_value(t) for t in types)
                or any(not scalar(t) and not record_value(t) and not re.fullmatch(r"&(?:mut:)?[A-Za-z0-9_]+", t) for t in params)):
            raise ValueError("invalid open DCI name or signature")
        return cls(name, symbol, types, params, result, bool(kind))


def read_requests(files):
    requests, layouts = {}, {}
    for path in files:
        for number, line in enumerate(Path(path).read_text(encoding="utf8").splitlines(), 1):
            columns = line.split("\t")
            if ((columns[0] == "@layout" and len(columns) == 7)
                    or (columns[0] == "record" and len(columns) in {5, 7})):
                item = Layout.parse(columns)
                table, key = layouts, item.key
            elif len(columns) in {5, 6}:
                item = Request.parse(columns)
                table, key = requests, item.symbol
            else:
                raise ValueError(f"{path}:{number}: malformed DCI request")
            if table.setdefault(key, item) != item:
                raise ValueError(f"conflicting open DCI bindings for {key}")
    graph = TopologicalSorter()
    for key, layout in sorted(layouts.items()):
        types = (*layout.args, *(storage_parts(field[1])[1] for field in layout.fields))
        dependencies = [t[4:] for t in types if record_value(t)]
        for dependency in dependencies:
            if dependency not in layouts:
                raise ValueError(f"missing layout for {dependency} required by {key}")
        graph.add(key, *dependencies)
    try:
        ordered = {key: layouts[key] for key in graph.static_order()}
    except CycleError as error:
        raise ValueError("cyclic open DCI layouts: " + " -> ".join(error.args[1])) from error
    return [requests[key] for key in sorted(requests)], ordered


def value_type(ty, layouts, *, cpp):
    if record_value(ty):
        layout = layouts.get(ty[4:])
        if layout is None:
            raise ValueError(f"missing layout for {ty}")
        return layout.alias
    return CPP_TYPES[ty] if cpp else {"void": "()", "rawptr": "*mut core::ffi::c_void"}.get(ty, ty)


def param_info(params, layouts, *, cpp):
    spellings, owners = [], []
    for ty in params:
        owner = None
        if ty.startswith("&"):
            mutable = ty.startswith("&mut:")
            key = ty[5:] if mutable else ty[1:]
            owner = layouts.get(key)
            if owner is None and not scalar(key):
                raise ValueError(f"missing layout for borrowed record {key}")
            base = owner.alias if owner is not None else value_type(key, layouts, cpp=cpp)
            if cpp:
                spelling = base + ("&" if mutable else " const&")
            else:
                spelling = ("&mut " if mutable else "&") + base
        else:
            spelling = value_type(ty, layouts, cpp=cpp)
        spellings.append(spelling)
        owners.append(owner)
    return spellings, owners


def bridge_symbol(req):
    if any(record_value(t) or t in {"bool", "i8", "u8", "i16", "u16"} for t in (*req.params, req.result)):
        return "__vyx_dci_bridge" + req.symbol
    return req.symbol


def member_request(req, owners):
    matches = bool(owners and owners[0] and owners[0].path
                   and req.path.rpartition(".")[0] == owners[0].path)
    if req.member and not matches:
        raise ValueError(f"DCI member {req.path} requires a receiver of its declaring record")
    return matches


def cpp_wrapper(req, layouts):
    params, owners = param_info(req.params, layouts, cpp=True)
    result = value_type(req.result, layouts, cpp=True)
    out = record_value(req.result)
    signature = [f"{result} *out"] if out else []
    signature += [f"{t} const* a{i}" if record_value(kind) else f"{t} a{i}"
                  for i, (kind, t) in enumerate(zip(req.params, params))]
    method = member_request(req, owners)
    if method:
        const = "" if req.params[0].startswith("&mut:") else " const"
        member = req.path.rpartition(".")[2]
        target = f"{owners[0].alias}::{member}"
        if req.member and req.types:
            target += "<" + ", ".join(value_type(t, layouts, cpp=True) for t in req.types) + ">"
        proto = f"{result} ({owners[0].alias}::*)({', '.join(params[1:])}){const}"
        call = "(a0.*f)"
    else:
        template_args = ", ".join(value_type(t, layouts, cpp=True) for t in req.types)
        target = "::" + req.path.replace(".", "::") + "<" + template_args + ">"
        proto = f"{result} (*)({', '.join(params)})"
        call = "f"
    args = ", ".join(("*" if record_value(req.params[i]) else "") + f"a{i}"
                     for i in range(1 if method else 0, len(params)))
    invoke = f"{call}({args})"
    body = f"auto value = {invoke}; __builtin_memcpy(out, &value, sizeof(value));" if out else f"return {invoke};"
    return (f'extern "C" {"void" if out else result} {bridge_symbol(req)}({", ".join(signature)}) noexcept {{\n'
            f'    using Signature = {proto};\n'
            f'    constexpr Signature f = static_cast<Signature>(&{target});\n'
            f'    {body}\n}}\n')


def rust_wrapper(req, layouts):
    params, owners = param_info(req.params, layouts, cpp=False)
    result = value_type(req.result, layouts, cpp=False)
    out = record_value(req.result)
    signature = [f"out: *mut {result}"] if out else []
    signature += [f"a{i}: &{t}" if record_value(kind) else f"a{i}: {t}"
                  for i, (kind, t) in enumerate(zip(req.params, params))]
    args = ", ".join(("*" if record_value(kind) else "") + f"a{i}" for i, kind in enumerate(req.params))
    method = member_request(req, owners)
    if method:
        target = owners[0].alias + "::" + req.path.rpartition(".")[2]
        if req.member and req.types:
            target += "::<" + ", ".join(value_type(t, layouts, cpp=False) for t in req.types) + ">"
    else:
        template_args = ", ".join(value_type(t, layouts, cpp=False) for t in req.types)
        target = "producer::" + req.path.replace(".", "::") + "::<" + template_args + ">"
    invoke = f"f({args})"
    body = f"unsafe {{ out.write({invoke}); }}" if out else invoke
    return (f'#[unsafe(no_mangle)]\npub extern "C" fn {bridge_symbol(req)}({", ".join(signature)}) -> '
            f'{"()" if out else result} {{\n'
            f'    let f: fn({", ".join(params)}) -> {result} = {target};\n    {body}\n}}\n')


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
            source.write_text("".join(l.cpp(layouts) for l in layouts.values()) + "".join(cpp_wrapper(r, layouts) for r in requests), encoding="utf8")
            command = [args.compiler, "-std=c++20", "--target=" + args.target,
                       *args.compiler_arg, "-include", str(provider), "-c", str(source), "-o", str(artifact)]
        else:
            lib = work / "libproducer.rlib"
            compiler = [args.compiler, "--edition=2021", "--target", args.target, "-Cpanic=abort", *args.compiler_arg]
            subprocess.run([*compiler, "--crate-name", "vyx_dci_producer", "--crate-type=rlib",
                            str(provider), "-o", str(lib)], check=True)
            source = work / "bridge.rs"
            source.write_text("".join(l.rust(layouts) for l in layouts.values()) + "".join(rust_wrapper(r, layouts) for r in requests), encoding="utf8")
            command = [*compiler, "--crate-name", "vyx_dci_bridge", "--crate-type=staticlib",
                       "--print=native-static-libs", "--extern", "producer=" + str(lib), str(source), "-o", str(artifact)]
        subprocess.run(command, check=True)
        artifact.replace(output)
    return 0
