"""Trivial native records. Verify storage and lower boundary values before LLVM lowering."""

from dataclasses import dataclass
from functools import lru_cache
import hashlib
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace

if __package__:
    from . import dci_adapter_msvc as adapter
else:
    import dci_adapter_msvc as adapter

IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
CTYPES = {
    "i8": "signed char",
    "u8": "unsigned char",
    "i16": "short",
    "u16": "unsigned short",
    "i32": "int",
    "u32": "unsigned",
    "i64": "long long",
    "u64": "unsigned long long",
    "f32": "float",
    "f64": "double",
    "rawptr": "void *",
    "void": "void",
}
CARRIERS = {"float": "f32", "double": "f64", "ptr": "!llvm.ptr"}


@dataclass(frozen=True)
class Shape:
    name: str
    fields: tuple = ()

    def key(self):
        if not self.fields:
            return self.name
        return (
            self.name + "{" + ",".join(n + "=" + t.key() for n, t in self.fields) + "}"
        )

    def mlir(self):
        if self.fields:
            body = ", ".join(t.mlir().removeprefix("!llvm.") for _, t in self.fields)
            return "!llvm.struct<(" + body + ")>"
        if self.name.startswith("*") or self.name == "rawptr":
            return "!llvm.ptr"
        return self.name.replace("u", "i") if self.name != "void" else "()"

    def ctype(self):
        if self.fields:
            return "struct rec_" + self.name
        if self.name.startswith("*"):
            return CTYPES[self.name[1:]] + "*"
        return CTYPES[self.name]


def parse_shape(text):
    tokens = re.findall(r"\*?[A-Za-z_]\w*|[{},=]", text, re.ASCII)
    if "".join(tokens) != text:
        raise ValueError("invalid Vyx record description")

    def read(pos):
        if pos >= len(tokens):
            raise ValueError("incomplete record description")
        name = tokens[pos]
        pos += 1
        fields = []
        if pos < len(tokens) and tokens[pos] == "{":
            if not IDENT.fullmatch(name):
                raise ValueError("invalid record name")
            while True:
                if (
                    pos + 3 >= len(tokens)
                    or not IDENT.fullmatch(tokens[pos + 1])
                    or tokens[pos + 2] != "="
                ):
                    raise ValueError("invalid record field")
                field = tokens[pos + 1]
                ty, pos = read(pos + 3)
                fields.append((field, ty))
                if pos >= len(tokens) or tokens[pos] not in {",", "}"}:
                    raise ValueError("unterminated record")
                if tokens[pos] == "}":
                    pos += 1
                    break
        elif name.lstrip("*") not in CTYPES:
            raise ValueError("unsupported record member")
        return Shape(name, tuple(fields)), pos

    shape, end = read(0)
    if end != len(tokens):
        raise ValueError("trailing record description")
    return shape


def source_shape(ty, layouts, active=()):
    if __package__:
        from .vyx_direct import direct_type
    else:
        from vyx_direct import direct_type
    if ty.get("kind") not in {"class", "record"} or ty.get("reference", "value") != "value":
        return Shape(direct_type({"type": ty, "ownership": "copy"}))
    name = ty["name"]
    layout = layouts.get(name)
    if (
        not layout
        or name in active
        or not IDENT.fullmatch(name)
        or not layout.get("is_pod")
        or not layout.get("is_trivially_destructible")
        or layout.get("has_vtable")
        or layout.get("bases")
        or not layout.get("fields")
    ):
        raise ValueError("unsupported by-value record representation")
    fields = []
    for field in layout["fields"]:
        if (
            not IDENT.fullmatch(field["name"])
            or field.get("visibility", "public") != "public"
            or field.get("bitfield")
            or field.get("is_readonly")
            or field["type"].get("pointee_const")
        ):
            raise ValueError("unsupported by-value record field")
        fields.append(
            (field["name"], source_shape(field["type"], layouts, active + (name,)))
        )
    return Shape(name, tuple(fields))


def records(types):
    found = {}

    def visit(t):
        if t.fields:
            for _, member in t.fields:
                visit(member)
            if t.name in found and found[t.name] != t:
                raise ValueError("conflicting by-value record definitions")
            found[t.name] = t

    for ty in types:
        visit(ty)
    return list(found.values())


def measure(clang, types, width):
    if __package__:
        from .vyx_direct import target_flags
    else:
        from vyx_direct import target_flags
    return _measure(clang, types, width, target_flags())


@lru_cache(maxsize=128)
def _measure(clang, types, width, flags):
    shapes = records(types)
    source = []
    for idx, s in enumerate(shapes):
        source.append(
            s.ctype()
            + "{"
            + "".join(t.ctype() + " f_" + n + ";" for n, t in s.fields)
            + "};"
        )
        source += [
            f"extern void vyx_arg{idx}({s.ctype()});",
            f"extern {s.ctype()} vyx_ret{idx}(void);",
            f"void probe{idx}(void) {{ vyx_arg{idx}(vyx_ret{idx}()); }}",
        ]
        dims = ["sizeof(" + s.ctype() + ")", "_Alignof(" + s.ctype() + ")"]
        dims += [f"__builtin_offsetof({s.ctype()}, f_{n})" for n, _ in s.fields]
        source.append(f"int dims{idx}[]={{" + ",".join(dims) + "};")
    result = types[-1]
    args = types[:-1]
    source += [
        "extern "
        + result.ctype()
        + " vyx_frame("
        + (", ".join(t.ctype() for t in args) or "void")
        + ");",
        "void frame_probe("
        + (", ".join(t.ctype() + f"* p{i}" for i, t in enumerate(args)) or "void")
        + ") { (void)vyx_frame("
        + ", ".join(f"*p{i}" for i in range(len(args)))
        + "); }",
    ]
    ir = subprocess.check_output(
        [clang, *flags, "-x", "c", "-S", "-emit-llvm", "-o", "-", "-"],
        input="\n".join(source),
        text=True,
    )
    layouts, plans = {}, {}

    def ref(ty):
        if ty.fields:
            return {"kind": "class", "name": ty.name, "reference": "value"}
        if ty.mlir() == "!llvm.ptr":
            name = "void" if ty.name == "rawptr" else ty.name[1:]
            return {
                "kind": "primitive",
                "name": name,
                "reference": "pointer",
                "nullable": True,
                "pointee": {"kind": "primitive", "reference": "value", "name": name},
            }
        return {"kind": "primitive", "name": ty.name, "reference": "value"}

    for idx, s in enumerate(shapes):
        line = re.search(rf"^@dims{idx} = [^\n]*?\] \[([^\]]+)\]", ir, re.M)
        if not line:
            raise ValueError("Clang did not report record layout")
        size, align, *offsets = map(int, re.findall(r"i32 (\d+)", line[1]))
        layouts[s.name] = {
            "type_name": s.name,
            "size": size,
            "alignment": align,
            "representation": "stable",
            "is_pod": True,
            "is_trivially_destructible": True,
            "has_vtable": False,
            "fields": [
                {"name": n, "offset": o, "type": ref(t), "visibility": "public"}
                for (n, t), o in zip(s.fields, offsets)
            ],
        }
        sig = adapter._clang_ir_argument_classes(ir, idx)
        if not sig:
            raise ValueError("Clang did not report by-value ABI")
        sig["trivially_copyable"] = True
        record = SimpleNamespace(type_name=s.name, size=size, alignment=align)
        for role in ("parameter", "return"):
            try:
                plan = adapter.itanium_aggregate_lowering(record, role, sig, width)
            except adapter.AdapterContractError as error:
                raise ValueError(str(error)) from error
            plan.pop("type")
            plans[s, role] = plan
    # Register exhaustion (e.g. SysV AMD64) can change an individual
    # argument from two register pieces to a byval stack slot.
    decl = re.search(r"^declare ([^\n]*?)@vyx_frame\((.*)\)[^\n]*$", ir, re.M)
    if not decl:
        raise ValueError("missing whole-call ABI probe")
    def narrow_plan(t, spelling):
        return {"passing": "direct", "size": int(t.name[1:]) // 8,
                "attributes": re.findall(r"\b(?:signext|zeroext)\b", spelling)}
    if result.name in {"i8", "u8", "i16", "u16"}:
        plans[result, "return"] = narrow_plan(result, decl[1])
    physical = adapter._split_ir_params(decl[2])
    has_sret = bool(physical and "sret(" in physical[0])
    if has_sret != (plans.get((result, "return"), {}).get("passing") == "sret"):
        raise ValueError("unsupported whole-call return carrier")
    if has_sret:
        physical.pop(0)
    index = 0
    for i, t in enumerate(args):
        if t.fields:
            plan = plans[t, "parameter"].copy()
            if index < len(physical) and "byval(" in physical[index]:
                plan = dict(
                    size=plan["size"],
                    alignment=plan["alignment"],
                    passing="byval",
                    attributes=["byval"],
                )
            plans[i, "parameter"] = plan
        else:
            plan = {}
        for expected, _ in pieces(t, plan):
            token = (
                adapter._ir_leading_type(physical[index])
                if index < len(physical)
                else None
            )
            if not token or carrier(token) != expected:
                raise ValueError("unsupported whole-call argument carrier")
            if t.name in {"i8", "u8", "i16", "u16"}:
                plans[i, "parameter"] = narrow_plan(t, physical[index])
            index += 1
    if index != len(physical):
        raise ValueError("unsupported whole-call record ABI")
    return layouts, plans


def carrier(token):
    if re.fullmatch(r"i\d+", token):
        return token
    if token in CARRIERS:
        return CARRIERS[token]
    v = re.fullmatch(r"<(\d+) x (float|double|i\d+)>", token)
    if v:
        return "vector<" + v[1] + "x" + carrier(v[2]) + ">"
    raise ValueError("unsupported register carrier " + token)


def pieces(s, plan):
    if not s.fields:
        return [(s.mlir(), 0)]
    mode = plan["passing"]
    if mode in {"indirect", "sret", "byval"}:
        return [("!llvm.ptr", 0)]
    if mode not in {"split", "coerce"}:
        raise ValueError("unsupported aggregate passing " + mode)
    if "registers" in plan:
        return [
            (carrier(t), o) for t, o in zip(plan["registers"], plan["register_offsets"])
        ]
    t = plan["coerce_to"]["name"]
    return [(carrier(t) if t.startswith("<") else t, 0)]


def render(link, logical, params, result, plans, importing):
    # Each ABI coercion copies the object representation through its own stack
    # slot. Bytes belonging to independent operands never share a slot.
    if not re.fullmatch(r"[A-Za-z_?$][\w?$@.]*", link, re.ASCII) or not IDENT.fullmatch(
        logical
    ):
        raise ValueError("unsupported DCI linkage spelling")
    link = '@"' + link + '"'
    logical = "@" + logical
    physical, physical_decl, native_args = [], [], []
    body = ["    %one = arith.constant 1 : i32"]
    counter = 0

    def op(rhs):
        nonlocal counter
        counter += 1
        name = f"%t{counter}"
        body.append("    " + name + " = " + rhs)
        return name

    def alloc(ty):
        return op(f"llvm.alloca %one x {ty} : (i32) -> !llvm.ptr")

    def addr(ptr, offset):
        if not offset:
            return ptr
        return op(f"llvm.getelementptr {ptr}[{offset}] : (!llvm.ptr) -> !llvm.ptr, i8")

    def load(ptr, ty):
        return op(f"llvm.load {ptr} {{alignment = 1 : i64}} : !llvm.ptr -> {ty}")

    def store(ptr, val, ty):
        body.append(
            f"    llvm.store {val}, {ptr} {{alignment = 1 : i64}} : {ty}, !llvm.ptr"
        )

    def physical_param(ty, attrs=""):
        name = f"%p{len(physical)}"
        physical.append(ty)
        physical_decl.append((name, ty + attrs))
        return name

    def attrs(mode, s):
        return " {llvm." + mode + " = " + s.mlir() + "}"

    logical_types = [s.mlir() for s in params]
    logical_args = [f"%a{i}" for i in range(len(params))]
    rplan = plans.get((result, "return"), {})
    sret = rplan.get("passing") == "sret"
    rty = result.mlir()
    rpieces = pieces(result, rplan)
    if sret:
        rslot = physical_param("!llvm.ptr", attrs("sret", result))
        if importing:
            rslot = alloc(rty)
            native_args.append(rslot)
        native_result = "()"
    elif len(rpieces) == 1:
        native_result = rpieces[0][0]
    else:
        native_result = "!llvm.struct<(" + ", ".join(t for t, _ in rpieces) + ")>"
    for i, s in enumerate(params):
        plan = plans.get((i, "parameter"), {})
        parts = pieces(s, plan)
        indirect = plan.get("passing") in {"byval", "indirect"}
        ptr = None
        if s.fields and (importing or not indirect):
            ptr = alloc(s.mlir())
            if importing:
                store(ptr, logical_args[i], s.mlir())
        for ty, off in parts:
            abi_attrs = attrs("byval", s) if plan.get("passing") == "byval" else ""
            if not s.fields and plan.get("attributes"):
                abi_attrs = " {llvm." + plan["attributes"][0] + "}"
            p = physical_param(ty, abi_attrs)
            if importing:
                native_args.append(
                    (ptr if indirect else load(addr(ptr, off), ty))
                    if s.fields
                    else logical_args[i]
                )
            elif s.fields:
                if indirect:
                    ptr = p
                else:
                    store(addr(ptr, off), p, ty)
            else:
                logical_args[i] = p
        if not importing and s.fields:
            logical_args[i] = load(ptr, s.mlir())

    def call(name, args, types, ty):
        rhs = (
            f"func.call {name}("
            + ", ".join(args)
            + ") : ("
            + ", ".join(types)
            + ") -> "
            + ty
        )
        if ty != "()":
            return op(rhs)
        body.append("    " + rhs)

    if importing:
        val = call(link, native_args, physical, native_result)
        if result.fields:
            if not sret:
                rslot = alloc(rty)
                for i, (ty, off) in enumerate(rpieces):
                    part = (
                        val
                        if len(rpieces) == 1
                        else op(f"llvm.extractvalue {val}[{i}] : {native_result}")
                    )
                    store(addr(rslot, off), part, ty)
            val = load(rslot, rty)
    else:
        val = call(logical, logical_args, logical_types, rty)
        if result.fields:
            if not sret:
                rslot = alloc(rty)
            store(rslot, val, rty)
            if not sret:
                val = (
                    op("llvm.mlir.undef : " + native_result)
                    if len(rpieces) > 1
                    else None
                )
                for i, (ty, off) in enumerate(rpieces):
                    part = load(addr(rslot, off), ty)
                    val = (
                        part
                        if len(rpieces) == 1
                        else op(
                            f"llvm.insertvalue {part}, {val}[{i}] : {native_result}"
                        )
                    )
    ret = rty if importing else native_result
    body.append("    func.return" + (f" {val} : {ret}" if ret != "()" else ""))

    def signature(name, args, ret):
        return (
            name + "(" + ", ".join(args) + ")" + (" -> " + ret if ret != "()" else "")
        )

    result_decl = native_result
    if not result.fields and rplan.get("attributes"):
        result_decl = "(" + native_result + " {llvm." + rplan["attributes"][0] + "})"

    if importing:
        header = (
            "  func.func private "
            + signature(link, [ty for _, ty in physical_decl], result_decl)
            + "\n"
        )
        # Linkonce allows identical imports in separate compilation units.
        header += (
            "  func.func "
            + signature(
                logical, [f"%a{i}: {t}" for i, t in enumerate(logical_types)], rty
            )
            + " attributes {llvm.linkage = #llvm.linkage<linkonce_odr>}"
        )
    else:
        header = "  func.func " + signature(
            link, [n + ": " + ty for n, ty in physical_decl], result_decl
        )
    return header + " {\n" + "\n".join(body) + "\n  }\n"


# MLIR 18 exports argument and result attributes on llvm.func, but drops them
# from calls. Restore the measured integer extensions on direct call sites in
# the unoptimized IR, before LLVM code generation and shared-ABI EH lowering.
def apply_call_attributes(source, destination):
    symbol = r'@(?:"[^"]+"|[-\w.$]+)'
    declaration = re.compile(r"^declare (.+?) (" + symbol + r")\((.*)\)")
    call = re.compile(r"^(\s*(?:%[-\w.$]+ = )?call )(.+?) (" + symbol + r")\((.*)\)")
    extension = re.compile(r"\b(signext|zeroext)\b")
    lines = Path(source).read_text(encoding="utf8").splitlines()
    signatures = {}
    for line in lines:
        match = declaration.match(line)
        if match and extension.search(line):
            ret, name, args = match.groups()
            signatures[name] = (extension.findall(ret),
                                [extension.findall(a) for a in adapter._split_ir_params(args)])
    for i, line in enumerate(lines):
        match = call.match(line)
        if not match or match[3] not in signatures:
            continue
        prefix, ret, name, args = match.groups()
        result_attrs, arg_attrs = signatures[name]
        arguments = adapter._split_ir_params(args)
        if len(arguments) != len(arg_attrs):
            raise ValueError("DCI call argument count differs from its ABI declaration")
        for j, (arg, attrs) in enumerate(zip(arguments, arg_attrs)):
            if attrs and not extension.search(arg):
                ty, value = arg.split(" ", 1)
                arguments[j] = " ".join([ty, *attrs, value])
        if result_attrs and not extension.search(ret):
            ret = " ".join([*result_attrs, ret])
        lines[i] = f"{prefix}{ret} {name}({', '.join(arguments)})" + line[match.end():]
    Path(destination).write_text("\n".join(lines) + "\n", encoding="utf8")


def compare_plan(actual, expected):
    relevant = {
        "passing",
        "registers",
        "register_offsets",
        "coerce_to",
        "attributes",
        "size",
        "alignment",
    }
    if set(actual) - relevant - {"type", "name", "index", "reason"}:
        return False
    for k in relevant:
        if k == "coerce_to":
            def carrier(plan):
                name = (plan.get(k) or {}).get("name", "")
                return re.sub(r"^u(8|16|32|64|128)$", r"i\1", name)
            if carrier(actual) != carrier(expected):
                return False
        elif k == "alignment" and k not in actual and actual.get("passing") == "coerce":
            continue  # Direct register coercion has no indirect argument alignment.
        elif actual.get(k) != expected.get(k):
            return False
    return True


def import_binding(clang, symbol, layouts, width, scalar_check):
    vals = [*symbol["params"], symbol.get("return")]
    if any(
        v
        and v["type"].get("kind") in {"class", "record"}
        and (
            v.get("ownership") != "copy"
            or v["type"].get("reference", "value") != "value"
        )
        for v in vals
    ):
        return None
    if __package__:
        from .vyx_direct import direct_type
    else:
        from vyx_direct import direct_type

    try:
        types = tuple(
            (
                source_shape(v["type"], layouts)
                if v["type"]["kind"] in {"class", "record"}
                else Shape(direct_type(v, result=i == len(vals) - 1))
            )
            if v
            else Shape("void")
            for i, v in enumerate(vals)
        )
    except ValueError:
        return None
    local, plans = measure(clang, types, width)
    for name, layout in local.items():
        actual = layouts[name]
        if (
            layout["size"],
            layout["alignment"],
            [f["offset"] for f in layout["fields"]],
        ) != (
            actual["size"],
            actual["alignment"],
            [f["offset"] for f in actual["fields"]],
        ):
            raise ValueError("DCI record layout mismatch: " + name)
    abi = symbol["abi"]
    actuals = abi.get("parameters", [])
    if len(actuals) != len(types) - 1:
        return None
    for i, (ty, v, actual) in enumerate(zip(types, vals, [*actuals, abi["return"]])):
        res = i == len(types) - 1
        if ty.fields:
            if (
                actual.get("type", v["type"]) != v["type"]
                or (not res and actual.get("index", i) != i)
                or not compare_plan(
                    actual, plans[ty, "return"] if res else plans[i, "parameter"]
                )
            ):
                raise ValueError("DCI aggregate ABI lowering mismatch")
        else:
            plan = plans.get((ty, "return") if res else (i, "parameter"), {})
            if "attributes" in plan and "attributes" in actual:
                if actual["attributes"] != plan["attributes"]:
                    raise ValueError("DCI scalar ABI extension mismatch")
                actual = {k: a for k, a in actual.items() if k != "attributes"}
            if not scalar_check(actual, v, width // 8, None if res else i):
                return None
    key = (
        ":".join([symbol["name"], *(t.key() for t in types[:-1])])
        + "->"
        + types[-1].key()
    )
    logical = (
        "__vyx_dci_record_"
        + hashlib.sha256((key + " " + symbol["link_name"]).encode()).hexdigest()[:24]
    )
    wrapper = render(symbol["link_name"], logical, types[:-1], types[-1], plans, True)
    if any(set(p.get("attributes", ())) & {"signext", "zeroext"} for p in plans.values()):
        wrapper = "// vyx-dci-call-extensions\n" + wrapper
    return key, logical + "\t" + wrapper.replace("\n", "\x1e")


def export(clang, request, path, document, width):
    from pathlib import Path
    if __package__:
        from . import dcib
        from .vyx_direct import validate
    else:
        import dcib
        from vyx_direct import validate

    out = []
    doc = dcib.decode(Path(path).read_bytes()) if document else None
    all_layouts = {}
    for line in Path(request).read_text().splitlines():
        link, logical, key = line.split("\t")
        arguments, returned = key.split("->")
        types = tuple(map(parse_shape, [*arguments.split(":")[1:], returned]))
        layouts, plans = measure(clang, types, width)
        if document:
            for name, layout in layouts.items():
                if name in all_layouts and all_layouts[name] != layout:
                    raise ValueError("conflicting DCI layouts for " + name)
                all_layouts[name] = layout
            s = next(
                sym for sym in doc["exports"]["symbols"] if sym["link_name"] == link
            )
            for i, t in enumerate(types[:-1]):
                if (i, "parameter") in plans:
                    s["abi"]["parameters"][i].update(plans[i, "parameter"])
            if (types[-1], "return") in plans:
                s["abi"]["return"].update(plans[types[-1], "return"])
        else:
            out.append(render(link, logical, types[:-1], types[-1], plans, False))
    if document:
        doc["exports"]["layouts"] = [all_layouts[n] for n in sorted(all_layouts)]
        if all_layouts:
            doc["profile"].update(id="dci.vyx.records", level="L2")
        validate(doc)
        Path(path).write_bytes(dcib.encode(doc))
    else:
        Path(path).write_bytes("".join(out).encode())
