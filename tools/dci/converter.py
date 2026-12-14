"""Contract-to-Vyx Converter. This module never invokes a producer compiler.

Declarations retain their measured entity identities. The Consumer validates
edited definitions against the original contract at compilation time.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import json
import os
from pathlib import Path
import re

if __package__:
    from .cpp_operators import ORDERING_TYPES, operator_name
else:
    from cpp_operators import ORDERING_TYPES, operator_name

class ConversionError(ValueError):
    pass


VYX_RESERVED = set("fn if as i8 u8 is in let var use for mut new asm i16 i32 i64 u16 u32 u64 f32 f64 true enum impl elif else case null self task fail type when bool char void false class error while match break yield async await const defer bench trait where macro isize usize struct import module export extern return public static unsafe rawptr default private newtype concept foreach continue internal override comptime protocol requires volatile interface protected static_assert".split())
RECORD_SCALARS = {"i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64", "f32", "f64"}
IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")


def field_dimensions(ty, layouts, width, active):
    name = ty["name"]
    if ty.get("reference", "value") == "value" and ty.get("kind") in {"class", "record"}:
        nested = layouts[name]
        record_alignment(nested, layouts, width, active)
        return nested["size"], nested["alignment"]
    if ty.get("kind") != "primitive" or ty.get("unsupported_reason"):
        raise ConversionError("unsupported by-value record field type")
    if ty.get("reference") == "pointer" and name in RECORD_SCALARS | {"void"}:
        inner = False
        while ty.get("reference") == "pointer":
            if ty.get("nullable") is not True or ty.get("pointee_const") or (inner and ty.get("pointer_const")):
                raise ConversionError("unsupported record field pointer qualifications")
            ty = ty.get("pointee") or {}
            if ty.get("kind") != "primitive" or ty.get("name") != name or ty.get("unsupported_reason"):
                raise ConversionError("unsupported record field pointee")
            inner = True
        if ty.get("reference", "value") == "value" and "pointee" not in ty:
            return width // 8, width // 8
    if ty.get("reference", "value") == "value" and "pointee" not in ty and name in RECORD_SCALARS:
        size = int(name[1:]) // 8
        return size, size
    raise ConversionError("unsupported by-value record field type")


def record_alignment(layout, layouts, width, active=()):
    """Find Vyx layout attributes that spell the measured field placement."""
    name = layout["type_name"]
    fields = layout.get("fields")
    if (name in active or name in VYX_RESERVED or not IDENT.fullmatch(name) or not layout.get("is_pod")
            or not layout.get("is_trivially_destructible") or layout.get("has_vtable")
            or layout.get("bases") or not fields):
        raise ConversionError("unsupported by-value record representation")
    dimensions = []
    for field in fields:
        if (not IDENT.fullmatch(field["name"]) or field["name"] in VYX_RESERVED
                or field.get("visibility", "public") != "public"
                or field.get("bitfield") or field.get("is_readonly") or field["type"].get("pointee_const")):
            raise ConversionError("unsupported by-value record field")
        dimensions.append(field_dimensions(field["type"], layouts, width, (*active, name)))

    def supported(pack, alignment):
        return (alignment > 0 and all(type(n) is int and 0 <= n <= 536870912 and n & (n - 1) == 0
                                      for n in (pack, alignment)))

    if "field_alignment_cap" in layout or "minimum_alignment" in layout:
        pack, alignment = layout.get("field_alignment_cap", 0), layout.get("minimum_alignment", 1)
        if not supported(pack, alignment):
            raise ConversionError("invalid record layout options")
        return pack, alignment
    target = layout["alignment"]
    if not supported(0, target):
        raise ConversionError("invalid record layout alignment")
    natural = max(alignment for _, alignment in dimensions)
    caps = [0]
    cap = 1
    while cap < natural:
        caps.append(cap)
        cap *= 2
    for pack in caps:
        alignment = min(natural, pack) if pack else natural
        if alignment > target:
            continue
        end = 0
        for (size, field_align), field in zip(dimensions, fields):
            field_align = min(field_align, pack) if pack else field_align
            offset = (end + field_align - 1) & -field_align
            if offset != field["offset"]:
                break
            end = offset + size
        else:
            if (end + target - 1) & -target == layout["size"]:
                return pack, target if target > alignment else 1
    raise ConversionError("DCI record layout mismatch: " + name)

def type_shape(ty: dict) -> str:
    if ty is None:
        return "void"  # The symbol schema uses null for a void return.
    if "type" in ty and "name" not in ty:
        return type_shape(ty["type"])
    reference = ty.get("reference", "value")
    if ty.get("kind") == "function":
        if reference != "pointer" or ty.get("calling_convention") != "cdecl" or ty.get("noexcept"):
            raise ConversionError("function pointer ABI has no matching Vyx cfn syntax")
        signature = ty["signature"]
        if signature.get("variadic"):
            raise ConversionError("variadic callbacks are unsupported")
        return "cfn(" + ",".join(type_shape(p) for p in signature["params"]) + ")->" + type_shape(signature["return"])
    name = ty["name"].replace("::", ".")
    if ty.get("kind") == "opaque" or ty.get("unsupported_reason"):
        raise ConversionError(f"unsupported DCI type: {name}")
    if reference in ("pointer", "pointer_const", "pointer_mut", "reference"):
        inner = type_shape(ty["pointee"]) if "pointee" in ty else name
        if reference == "reference":
            if ty.get("reference_kind", "lvalue") != "lvalue":
                raise ConversionError("rvalue references are unsupported")
            return ("&" if ty.get("pointee_const", False) else "&mut ") + inner
        return "rawptr" if inner == "void" else "*" + inner
    return name



def available_type(ty, owners):
    try:
        shape = type_shape(ty)
    except ConversionError:
        return False
    inner = ty.get("type", ty) if ty else {"kind": "primitive"}
    if "pointee" in inner:
        return available_type(inner["pointee"], owners)
    if inner.get("kind") == "function":
        signature = inner["signature"]
        return all(available_type(p, owners) for p in signature["params"]) and available_type(signature["return"], owners)
    if inner.get("kind") in {"class", "record"} and inner.get("name") not in owners:
        return False
    return bool(re.fullmatch(r"[A-Za-z_][\w.*&, <>():-]*", shape.lstrip("*& "))) and "..." not in shape



def path_literal(value):
    if not isinstance(value, str) or any(c in value for c in '\"\n\r\0'):
        raise ConversionError(f"invalid import path: {value!r}")
    return value.replace("\\", "/")


def default_literal(param):
    """Translate measured literal defaults, with type/range checks."""
    fact = param.get("default")
    if fact is None:
        return None
    if fact.get("kind") != "constant":
        raise ConversionError(fact.get("reason", "default argument requires producer evaluation"))
    ty, value = param["type"], fact.get("value")
    if ty.get("reference") in {"pointer", "pointer_const", "pointer_mut"} and value is None:
        return "null"
    if ty.get("kind") == "primitive" and ty.get("reference", "value") == "value":
        name = ty.get("name", "")
        if name == "bool" and type(value) is bool:
            return "true" if value else "false"
        match = re.fullmatch(r"([iu])(8|16|32|64)", name)
        if match and type(value) is int:
            bits, unsigned = int(match[2]), match[1] == "u"
            low, high = (0, (1 << bits) - 1) if unsigned else (-(1 << (bits - 1)), (1 << (bits - 1)) - 1)
            if low <= value <= high:
                return str(value)
    raise ConversionError("default constant does not match its measured parameter type/range")


def write_definition(path, source, force=False):
    """An explicit conversion must not overwrite an authored definition."""
    path = Path(path)
    data = source.encode("utf-8")
    if path.exists():
        if path.read_bytes() == data:
            return
        if not force:
            raise ConversionError(f"definition already exists: {path}; choose another output or explicitly use --force")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb" if force else "xb") as stream:
        stream.write(data)


def emit_native_entries(exports):
    declarations = {symbol["name"] for symbol in exports["symbols"]}
    wrappers = []
    for symbol in exports["symbols"]:
        entry = symbol.get("native_entry")
        if not entry:
            continue
        name, link = symbol["name"], entry["link_name"]
        if (not IDENT.fullmatch(name) or name in VYX_RESERVED or not IDENT.fullmatch(link)
                or link in VYX_RESERVED or link in declarations):
            raise ConversionError(f"invalid or duplicate native entry binding for {name}")
        declarations.add(link)
        generic, args = [], []
        carriers = entry["params"]
        call = [None] * len(carriers)
        for i, source in enumerate(symbol["params"]):
            slots = {p["component"]: index for index, p in enumerate(carriers) if p["source_parameter"] == i}
            var = f"arg{i}"
            if slots.keys() == {"data", "length"}:
                size = f"N{i}"
                generic.append(f"const {size}: usize")
                mut = "mut " if source["ownership"] == "borrow_mut" else ""
                args.append(f"{var}: &{mut}[u8; {size}]")
                data, length = slots["data"], slots["length"]
                call[data] = f"ptr_from_ref({var}) as {type_shape(carriers[data]['type'])}"
                call[length] = f"{size} as {type_shape(carriers[length]['type'])}"
            elif slots.keys() == {"value"}:
                slot = slots["value"]
                args.append(f"{var}: {type_shape(carriers[slot]['type'])}")
                call[slot] = var
            else:
                raise ConversionError(f"invalid native entry parameter mapping for {name}")
        if any(arg is None for arg in call):
            raise ConversionError(f"invalid native entry parameter mapping for {name}")
        shape = "".join(f"@{p['source_parameter']}:{p['component']}={p['source_ownership']};" for p in carriers)
        symbol.update(name=link, params=carriers, native_storage=shape)
        symbol["return"] = entry["return"]
        result = type_shape(entry["return"])
        action = "return " if entry["return"] else ""
        parameters = f"<{', '.join(generic)}>" if generic else ""
        wrappers.append(f"pub fn {name}{parameters}({', '.join(args)}) -> {result} "
                        f"{{ {action}{link}({', '.join(call)}); }}")
    return wrappers


def emit_resources(exports):
    symbols = exports["symbols"]
    by_link = {s.get("link_name"): s for s in symbols}
    occupied = {s["name"] for s in symbols} | {re.split(r"::|\.", l["type_name"])[-1] for l in exports["layouts"]}
    owners, wrappers = {}, []
    pointer = {"name": "void", "kind": "primitive", "reference": "pointer", "nullable": True,
               "pointee": {"name": "void", "kind": "primitive", "reference": "value"}}

    def reserve(name):
        if name in occupied or name in VYX_RESERVED or not IDENT.fullmatch(name):
            raise ConversionError(f"conflicting resource binding {name}")
        occupied.add(name)
        return name

    for factory in symbols:
        result = factory.get("return") or {}
        lifecycle = result.get("lifecycle") or {}
        if lifecycle.get("destruction") != "release":
            continue
        release = lifecycle["operations"]["release"]["symbol"]
        destroy = by_link.get(release)
        if not destroy or factory is destroy or len(destroy["params"]) != 1:
            raise ConversionError(f"missing resource release operation for {factory['name']}")
        if release not in owners:
            owner = reserve("Owned_" + destroy["name"])
            destroy["name"] = reserve("_dci_release_" + destroy["name"])
            destroy["native_storage"] = "!release;"
            owners[release] = owner
            destroy["params"][0].update(type=pointer, ownership="copy")
            wrappers += [f"pub struct {owner} {{ handle: rawptr }}", f"impl {owner} {{",
                         "    pub fn as_raw(&self) -> rawptr { return self.handle; }",
                         f"    fn drop(&mut self) -> void {{ {destroy['name']}(self.handle); }}", "}"]
        owner = owners[release]
        name = factory["name"]
        nullable = result["type"].get("nullable")
        factory["name"] = reserve("_dci_create_" + name)
        factory["native_storage"] = f"!{'nullable' if nullable else 'nonnull'}={release};"
        factory["return"] = dict(result, type=pointer, ownership="copy")
        params = ", ".join(f"a{i}: {type_shape(p['type'])}" for i, p in enumerate(factory["params"]))
        args = ", ".join(f"a{i}" for i in range(len(factory["params"])))
        if name in VYX_RESERVED or not IDENT.fullmatch(name):
            raise ConversionError(f"invalid resource factory name {name}")
        wrappers.append(f"pub fn {name}({params}) -> " + (f"Option<{owner}>" if nullable else owner) + " {")
        wrappers.append(f"    let address = {factory['name']}({args});")
        value = f"{owner} {{ handle: address }}"
        if nullable:
            wrappers.append("    if (ptr_is_null(address)) { return None; }")
            value = f"Some({value})"
        wrappers.extend((f"    return {value};", "}"))
    return wrappers


def byte_view_shape(layout, word):
    """Recognize a non-owning byte span by measured fields, in either order."""
    life = layout.get("lifecycle", {})
    if (layout.get("size") != 2 * word or layout.get("alignment") != word or layout.get("bases")
            or layout.get("has_vtable") or not layout.get("is_trivially_destructible")
            or life.get("destruction") != "trivial" or not life.get("copy_construct", {}).get("trivial")):
        return None
    parts = []
    for index, field in enumerate(layout.get("fields", [])):
        ty = field["type"]
        if (field.get("offset") != index * word or field.get("bitfield")
                or ty.get("kind") != "primitive" or ty.get("unsupported_reason")):
            return None
        if (ty.get("reference") == "pointer" and ty.get("pointee_const")
                and ty["name"] in {"char", "u8", "i8"} and ty.get("pointee", {}).get("name") == ty["name"]):
            parts.append("p")
        elif ty.get("reference") == "value" and ty["name"] == f"u{8 * word}":
            parts.append("n")
        else:
            return None
    return "".join(parts) if sorted(parts) == ["n", "p"] else None


def emit_borrowed_views(exports, word):
    """Emit synchronous text borrows only for const lvalue, direct-address parameters."""
    views = {layout["type_name"].replace("::", "."): shape for layout in exports["layouts"]
             if layout.get("parameter_view") and layout.get("representation") == "stable"
             and (shape := byte_view_shape(layout, word))}
    if not views:
        return []
    generated, records = [], set()
    for index, symbol in enumerate(exports["symbols"]):
        name = symbol.get("member_name") or symbol["name"]
        if (symbol.get("owner") or symbol["kind"] != "function" or not IDENT.fullmatch(name)
                or name in VYX_RESERVED or "native_storage" in symbol or symbol.get("native_entry")):
            continue
        params = deepcopy(symbol["params"])
        bindings, args, setup, actual = [], [], [], []
        plans = symbol["abi"]["parameters"]
        if len(plans) != len(params):
            continue
        for i, param in enumerate(params):
            ty = param["type"]
            var = f"arg{i}"
            shape = views.get(ty["name"].replace("::", "."))
            if (shape and param.get("ownership") == "borrow" and ty.get("reference") == "reference"
                    and ty.get("reference_kind") == "lvalue" and ty.get("pointee_const")
                    and plans[i].get("passing") == "direct"):
                bindings.append((i, ty["name"].replace("::", "."), shape))
                args.append(f"{var}: &str")
                setup.append(f"    let view{i} = _DciBytes_{shape} {{ data: {var}.as_ptr(), count: {var}.len() }};")
                actual.append(f"ptr_from_ref(&view{i}) as rawptr")
                param["type"] = {"kind": "primitive", "name": "void", "reference": "pointer"}
            elif ty.get("kind") == "primitive" and ty.get("reference") == "value" and param["ownership"] == "copy":
                args.append(f"{var}: {type_shape(ty)}")
                actual.append(var)
            else:
                bindings.clear()
                break
        if not bindings:
            continue
        result = symbol["return"]
        if result and (result.get("ownership") != "copy" or result["type"].get("kind") != "primitive"
                       or result["type"].get("reference") != "value"):
            continue
        for _, _, shape in bindings:
            if shape not in records:
                records.add(shape)
                fields = ", ".join("data: *u8" if k == "p" else "count: usize" for k in shape)
                generated.append(f"@[repr(C)] struct _DciBytes_{shape} {{ {fields} }}")
        private = f"_dci_borrow_{index}"
        claim = "".join(f"@{i}:view={owner}:{shape};" for i, owner, shape in bindings)
        symbol.update(name=private, member_name=private, params=params, native_storage=claim)
        action = "return " if result else ""
        generated.extend([f"pub fn {name}({', '.join(args)}) -> {type_shape(result)} {{", *setup,
                          f"    {action}{private}({', '.join(actual)});", "}"])
    return generated


def consumer_exports(document):
    """Project native ABI and ownership facts onto complete Vyx declarations."""
    if __package__:
        from .vyx_native_values import bind
    else:
        from vyx_native_values import bind
    original = bind(document)
    exports = deepcopy(original) if original is document["exports"] else original
    wrappers = exports.setdefault("vyx_wrappers", [])
    wrappers.extend(emit_borrowed_views(exports, document["target"]["pointer_width"] // 8))
    exports["layouts"] = [layout for layout in exports["layouts"] if not layout.get("parameter_view")]
    wrappers.extend(emit_native_entries(exports))
    wrappers.extend(emit_resources(exports))
    qualified = {}
    occupied = {layout["type_name"] for layout in exports["layouts"]}
    occupied.update(symbol["name"] for symbol in exports["symbols"])
    for layout in sorted(exports["layouts"], key=lambda item: item["type_name"]):
        name = layout["type_name"]
        parts = re.split(r"::|\.", name)
        if len(parts) < 2 or not all(re.fullmatch(r"[A-Za-z_]\w*", part) for part in parts):
            continue
        local = parts[-1]
        if local in occupied or local in VYX_RESERVED:
            local = "_dci_" + "_".join(f"{len(part)}_{part}" for part in parts)
            while local in occupied:
                local += "_"
        occupied.add(local)
        qualified[name] = local

    def rewrite(value):
        if isinstance(value, list):
            return [rewrite(item) for item in value]
        if isinstance(value, dict):
            result = {key: rewrite(item) for key, item in value.items()}
            for key in ("type_name", "owner"):
                if key in result:
                    if key == "type_name" and "fields" in result and result[key] in qualified:
                        result["producer_path"] = result[key].replace("::", ".")
                    result[key] = qualified.get(result[key], result[key])
            if result.get("kind") in {"class", "record"} and "name" in result:
                result["name"] = qualified.get(result["name"], result["name"])
            return result
        return value

    return rewrite(exports)


def emit_member_import(document, module, contract):
    out = [f"module {module};", "", f'@[dcib_import("{contract}")]', 'extern "dci" {']
    for cls in document["exports"]["classes"]:
        out.append(f'    // {cls["native"]}')
        out.append(f'    public {cls["name"]} {{')
        out.append('        _native: *u8,')
        for method in cls["members"]:
            formals = []
            results = []
            if method["return"]["type"] != "void":
                results.append(method["return"]["type"])
            for arg in method["params"]:
                if arg["ownership"] == "out":
                    results.append(arg["type"])
                    continue
                loan = {"borrow": "&", "borrow_mut": "&mut ", "copy": "", "move": "",
                        "share": "&"}[arg["ownership"]]
                value = arg["name"]
                if value == "self":
                    formals.append(loan + value)
                else:
                    formals.append(f'{value}: {loan}{arg["type"]}')
            drop = method["kind"] == "destructor"
            payload = results[0] if len(results) == 1 else "(" + ",".join(results) + ")"
            ret = "void" if drop else f"Result<{payload},i32>"
            prefix = "" if drop else "pub "
            out.append(f'        {prefix}fn {method["name"]}({", ".join(formals)}) -> {ret};')
        out.append('    }')
    return "\n".join([*out, "}", ""])


def emit_import(document, module, contract, headers=(), *, editable=True):
    if not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", module) or any(part in VYX_RESERVED for part in module.split(".")):
        raise ConversionError(f"invalid Vyx module: {module!r}")
    contract = path_literal(contract)
    if "member_code" in document:
        return emit_member_import(document, module, contract), []
    headers = [path_literal(header) for header in headers]
    exports = consumer_exports(document)
    exports["layouts"] = [layout for layout in exports["layouts"]
                          if layout.get("producer_path", "").replace(".", "::") not in ORDERING_TYPES]
    layouts = {s["type_name"]: s for s in exports["layouts"]
               if re.fullmatch(r"[A-Za-z_]\w*", s["type_name"])}
    rejected = [{"selector": s["type_name"], "reason": "native type has no representable Vyx name"}
                for s in exports["layouts"] if s["type_name"] not in layouts]
    width = document["target"]["pointer_width"]
    rust_records = {}
    for name, layout in list(layouts.items()):
        if "rust" not in layout:
            continue
        try:
            rust_records[name] = record_alignment(layout, layouts, width)
        except (ValueError, KeyError) as error:
            rejected.append({"selector": layout.get("producer_path", name), "reason": str(error)})
            del layouts[name]
    # A class must not advertise an inheritance edge to an omitted declaration.
    # Close this before admitting signatures containing those class identities.
    while True:
        missing = [name for name, layout in layouts.items()
                   if any(b["visibility"] == "public" and b["type_name"] not in layouts
                          for b in layout.get("bases", []))]
        if not missing:
            break
        for name in missing:
            rejected.append({"selector": name, "reason": "class requires unavailable consumer base declarations"})
            del layouts[name]
    symbols = exports["symbols"]
    groups = defaultdict(list)
    for s in symbols:
        owner = s.get("owner", "")
        if owner and owner not in layouts:
            rejected.append({"selector": s["name"], "reason": "method owner has no representable consumer declaration"})
            continue
        if s["visibility"] != "public" and not (s["visibility"] == "protected" and s.get("is_virtual")):
            continue
        if owner in rust_records and s.get("abi", {}).get("physical") != "llvm-ccc-v1":
            rejected.append({"selector": s["name"], "reason": "method requires a measured physical ABI"})
            continue
        name = s.get("member_name") or s["name"]
        if document.get("source", {}).get("language") == "cpp" and operator_name(name):
            rejected.append({"selector": s["name"], "reason": "use class-stub to generate Vyx operator methods"})
            continue
        if s["kind"] not in {"constructor", "destructor"} and not re.fullmatch(r"[A-Za-z_]\w*", name):
            rejected.append({"selector": s["name"], "reason": "native name has no supported consumer declaration syntax"})
            continue
        if name in VYX_RESERVED and not (owner and name == "new"):
            rejected.append({"selector": s["name"], "reason": "native member name is reserved by the consumer syntax"})
            continue
        if not all(available_type(p["type"], layouts) for p in s["params"]) or not available_type(s["return"], layouts):
            rejected.append({"selector": s["name"], "reason": "type is outside the representable consumer import surface"})
            continue
        shape = tuple(type_shape(p["type"]) for p in s["params"])
        groups[(owner, s["kind"], name, shape)].append(s)
    by_owner = defaultdict(list)
    for identity, overloads in groups.items():
        if len(overloads) > 1:
            rejected.append({"selector": repr(identity), "reason": "distinct native overloads have the same consumer parameter identity"})
            continue
        by_owner[identity[0]].append(overloads[0])
    comment = ("// Converted from a measured DCI contract; editable, checked by the Consumer."
               if editable else "// Generated DCI cache definition; regenerate through the Adapter/Converter pipeline.")
    out = [comment, f"module {module};", ""]
    out.append(f'@[dcib_import("{contract}")]')
    out += [f'@[cpp_include("{header}")]' for header in headers]
    out.append('extern "dci" {')
    records = set()
    for name, layout in layouts.items():
        if (by_owner[name] and name not in rust_records) or name in VYX_RESERVED:
            continue
        options = rust_records.get(name)
        if options is None:
            try:
                options = record_alignment(layout, layouts, width)
            except (ValueError, KeyError):
                continue
        pack, alignment = options
        fields = ", ".join("pub " + f["name"] + ": " + type_shape(f["type"]) for f in layout["fields"])
        if "producer_path" in layout:
            out.append(f"    @[dci_open({json.dumps(layout['producer_path'])})]")
        if pack:
            out.append(f"    @[packed({pack})]")
        if alignment > 1:
            out.append(f"    @[align({alignment})]")
        if by_owner[name]:
            out.append(f"    public {name} {{ {fields},")
            for method in by_owner[name]:
                receiver = method["abi"].get("receiver")
                args = []
                if receiver:
                    args.append({"borrow": "&self", "borrow_mut": "&mut self", "move": "self"}[receiver["ownership"]])
                for i, p in enumerate(method["params"]):
                    local = p["name"] if p["name"] not in VYX_RESERVED else f"p{i}"
                    args.append(f'{local}: {type_shape(p["type"])}')
                out.append(f'        pub fn {method["member_name"]}({", ".join(args)}) -> {type_shape(method["return"])};')
            out.append("    }")
        else:
            out.append(f"    public {name} {{ {fields} }}")
        records.add(name)
    def declaration(s):
        used, names = set(), []
        defaults = []
        # Vyx requires optional parameters to form a trailing suffix. Retain
        # the full native signature when an earlier default is unsupported.
        for p in s["params"]:
            try:
                defaults.append(default_literal(p))
            except ConversionError as error:
                defaults.append(None)
                rejected.append({"selector": s["name"], "parameter": p["name"],
                                 "reason": str(error), "scope": "default_argument"})
        first_optional = len(defaults)
        while first_optional and defaults[first_optional - 1] is not None:
            first_optional -= 1
        for i, p in enumerate(s["params"]):
            name = p.get("name", "")
            if not re.fullmatch(r"[A-Za-z_]\w*", name) or name in VYX_RESERVED or name in used:
                name = f"p{i}"
                while name in used:
                    name = "_" + name
            used.add(name)
            names.append(f'{name}: {type_shape(p["type"])}' +
                         (f" = {defaults[i]}" if i >= first_optional else ""))
        params = ", ".join(names)
        if s["kind"] == "constructor":
            return f'{s["owner"]}({params});'
        if s["kind"] == "destructor":
            return f'~{s["owner"]}();'
        result = type_shape(s["return"])
        visibility = "public " if s.get("owner") else ("" if "native_storage" in s else "pub ")
        return visibility + ("static " if s.get("is_static") else "") + ("virtual " if s.get("is_virtual") else "") + f'fn {s.get("member_name") or s["name"]}({params})' + (" const" if s.get("is_const") else "") + (f" -> {result}" if result != "void" else "") + ";"
    # Stable topological order also detects malformed or cyclic hierarchy facts.
    pending, done = {n: l for n, l in layouts.items() if n not in records}, set(records)
    while pending:
        ready = [name for name, l in pending.items() if all(b["type_name"] in done for b in l.get("bases", []) if b["type_name"] in layouts)]
        if not ready:
            raise ConversionError("cyclic measured C++ class hierarchy")
        for name in sorted(ready):
            layout = pending.pop(name)
            bases = [b for b in layout.get("bases", []) if b["visibility"] == "public"]
            base = " : " + ", ".join(b["type_name"] for b in bases) if bases else ""
            out.append(f"    class {name}{base} {{")
            for s in sorted(by_owner[name], key=lambda s: (s["member_name"], json.dumps(s["params"], sort_keys=True))):
                out.append("        " + declaration(s))
            out.append("    };")
            done.add(name)
    for s in sorted(by_owner[""], key=lambda s: (s["name"], s["link_name"])):
        if "native_storage" in s:
            out.append(f"    @[dci_native({json.dumps(s['link_name'])}, {json.dumps(s['native_storage'])})]")
        out.append("    " + declaration(s))
    out += ["}", *exports.get("vyx_wrappers", []), ""]
    return "\n".join(out), rejected
