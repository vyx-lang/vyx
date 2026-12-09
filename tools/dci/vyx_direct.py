"""Verified scalar and primitive-pointer Direct bindings for the Vyx frontend."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

if __package__:
    from . import dcib, dci_validate
    from .cpp_toolchains import canonical_target, target_info as describe_triple
else:
    import dcib
    import dci_validate
    from cpp_toolchains import canonical_target, target_info as describe_triple


NARROW = {"i8", "u8", "i16", "u16"}
SCALARS = NARROW | {"i32", "u32", "i64", "u64", "f32", "f64"}
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")


def target_flags():
    flags = json.loads(os.environ.get("VYX_TARGET_FLAGS", "[]"))
    triple = os.environ.get("VYX_TARGET_TRIPLE")
    if triple:
        flags.append("--target=" + triple)
    return tuple(flags)


def target_info(clang):
    ir = subprocess.check_output([clang, *target_flags(), "-x", "c", "-S", "-emit-llvm", "-", "-o", "-"],
                                 input="", text=True)
    triple = re.search(r'^target triple = "([^"]+)"', ir, re.M)[1]
    macros = dict(re.findall(r"^#define (\S+) (\S+)$", subprocess.check_output(
        [clang, *target_flags(), "-dM", "-E", "-x", "c", "-"], input="", text=True), re.M))
    return {"triple": triple, "architecture": triple.split("-")[0],
            "pointer_width": 8 * int(macros["__SIZEOF_POINTER__"]),
            "endianness": {"__ORDER_BIG_ENDIAN__": "big", "__ORDER_LITTLE_ENDIAN__": "little"}[
                macros["__BYTE_ORDER__"]], "abi": "system"}


def validate(doc):
    schema = json.loads((Path(__file__).parent / "schema/dci-1.0.schema.json").read_text(encoding="utf8"))
    errors = dci_validate.schema_errors(schema, doc)
    if not errors:
        errors = dci_validate.semantic_errors(doc, strict=True)
    if errors:
        raise ValueError("\n".join(errors))


def direct_type(value, *, result=False):
    ty = value["type"]
    if ty.get("kind") != "primitive" or ty.get("unsupported_reason"):
        raise ValueError("unsupported DCI type")
    name = ty["name"]
    reference = ty.get("reference", "value")
    ownership = value["ownership"]
    if reference == "value" and name in SCALARS and ownership == "copy" and "pointee" not in ty:
        return name
    if reference != "pointer" or name not in SCALARS | {"void"}:
        raise ValueError("unsupported DCI pointer type")
    allowed = {"copy", "borrow"} if result else {"copy", "borrow", "borrow_mut"}
    if ownership not in allowed or (ty.get("pointee_const") and (result or ownership == "borrow_mut")):
        raise ValueError("unsupported DCI pointer ownership or mutability")
    depth = 0
    while ty.get("reference", "value") == "pointer":
        if ty.get("nullable") is not True or (depth and (ty.get("pointer_const") or ty.get("pointee_const"))):
            raise ValueError("unsupported DCI pointer qualifications")
        ty = ty.get("pointee")
        if (not isinstance(ty, dict) or ty.get("kind") != "primitive" or ty.get("name") != name
                or ty.get("unsupported_reason")):
            raise ValueError("unsupported DCI pointee")
        depth += 1
    if ty.get("reference", "value") != "value" or "pointee" in ty:
        raise ValueError("unsupported DCI pointee")
    return "*" * (depth - 1) + "rawptr" if name == "void" else "*" * depth + name


def direct_lowering(lowering, value, pointer_bytes, index=None):
    if not isinstance(lowering, dict):
        return False
    allowed = {"passing", "type", "size"}
    if index is not None:
        allowed.update(("index", "name"))
        if lowering.get("index", index) != index:
            return False
    if set(lowering) - allowed:
        return False
    if value is None:
        return lowering.get("passing") == "ignore" or (
            lowering.get("passing") == "direct" and lowering.get("type", {}).get("name") == "void"
            and lowering["type"].get("kind") == "primitive"
            and lowering["type"].get("reference", "value") == "value" and lowering.get("size", 0) == 0)
    ty = value["type"]
    if ty.get("reference") == "pointer":
        size = pointer_bytes
    elif ty["name"] in SCALARS:
        size = int(ty["name"][1:]) // 8
    else:
        return False
    return (lowering.get("passing") == "direct" and lowering.get("type", ty) == ty
            and lowering.get("size", size) == size)


def direct_binding(symbol, conventions, root_flow, pointer_bytes, clang=None, layouts=None, unwind_abi=None):
    abi = symbol["abi"]
    flow = symbol.get("control_flow", {})
    boundary = flow.get("boundary", flow.get("default_boundary", root_flow.get("default_boundary")))
    propagation = flow.get("propagation", {})
    shared = (unwind_abi is not None and boundary == "shared_abi"
              and propagation.get("mode") == "shared_abi" and propagation.get("abi") == unwind_abi
              and root_flow.get("propagation", {}).get("abi") == unwind_abi
              and flow.get("unwind") in {"may_unwind", "no_unwind"})
    forbidden = (boundary == "no_unwind" and propagation.get("mode") == "forbidden"
                 and flow.get("unwind", "no_unwind") == "no_unwind")
    if (symbol["kind"] != "function" or symbol.get("visibility") != "public"
            or symbol.get("linkage") != "external" or symbol.get("owner")
            or abi.get("calling_convention") not in conventions or symbol.get("calling_convention") != abi.get("calling_convention")
            or abi.get("variadic") or abi.get("receiver") or abi.get("hidden_parameters")
            or not (shared or forbidden) or flow.get("boundary_action", "direct") != "direct"
            or symbol.get("this_adjust", 0) != 0):
        return None
    name, link = symbol["name"], symbol["link_name"]
    if not IDENTIFIER.fullmatch(name):
        return None
    params = symbol["params"]
    if any(v and (v["type"].get("kind") in {"class", "record"}
                  or (v["type"]["name"] in NARROW and v["type"].get("reference", "value") == "value"))
           for v in [*params, symbol["return"]]):
        if not clang:
            return None
        if __package__:
            from .vyx_records import import_binding
        else:
            from vyx_records import import_binding
        return import_binding(clang, symbol, layouts or {}, pointer_bytes * 8, direct_lowering)
    if not IDENTIFIER.fullmatch(link):
        return None
    lowered = abi.get("parameters", [])
    if len(lowered) != len(params) or any(not direct_lowering(a, v, pointer_bytes, i) for i, (a, v) in enumerate(zip(lowered, params))):
        return None
    result = symbol["return"]
    if not direct_lowering(abi.get("return"), result, pointer_bytes):
        return None
    try:
        key = ":".join([name] + [direct_type(p) for p in params])
        return key + "->" + (direct_type(result, result=True) if result else "void"), link
    except ValueError:
        return None


def import_contract(target, source, contract, output, destination=None, *, clang=None, unwind_abi=None):
    path = Path(source).parent / contract
    if destination and Path(destination).exists() and path.samefile(destination):
        raise ValueError("output would overwrite DCI contract")
    doc = dcib.decode(path.read_bytes())
    validate(doc)
    measured = dict(doc["target"])
    def abi_triple(triple):
        triple = re.sub(r"msvc[0-9.]+$", "msvc", canonical_target(triple))
        return re.sub(r"^(\w+)-(?:pc-|unknown-)?(windows|linux)-", r"\1-\2-", triple)
    measured["triple"] = abi_triple(measured["triple"])
    target["triple"] = abi_triple(target["triple"])
    if any(measured.get(k) != target[k] for k in ("triple", "pointer_width", "architecture", "endianness")):
        raise ValueError("DCI contract target mismatch")
    platform = describe_triple(target["triple"])
    families = {platform.abi_family}
    if doc["source"]["language"] in {"zig", "rust"}:
        if platform.architecture == "x86_64":
            families.add("win64" if platform.platform == "windows" else "sysv64")
        if platform.architecture == "aarch64":
            families.add("aapcs64")
    for key, allowed in (("abi", {"system", platform.abi_family}),
                         ("abi_family", families),
                         ("object_format", {platform.object_format})):
        if key in measured and measured[key] not in allowed:
            raise ValueError(f"DCI contract target mismatch: {key}")
    if ("direct" not in doc["profile"]["consumer_modes"] or doc.get("obligations")
            or doc["profile"].get("obligation_mode") == "required"):
        raise ValueError("DCI contract requires unsupported obligations or calling mode")
    conventions = {"cdecl", "c"}
    if target["architecture"] == "x86_64":
        conventions.add("win64" if "windows" in target["triple"] else "sysv64")
    elif target["architecture"] == "aarch64":
        conventions.add("aapcs64")
    rows = {}
    if __package__:
        from .converter import consumer_exports
    else:
        from converter import consumer_exports
    exports = consumer_exports(doc)
    if exports.get("native_value_bindings") and doc["control_flow"].get("default_boundary") == "shared_abi":
        if unwind_abi != doc["control_flow"]["propagation"]["abi"]:
            raise ValueError("native value contract requires matching shared unwind ABI")
    rows.update(exports.get("native_value_bindings", {}))
    layouts = {layout["type_name"]: layout for layout in exports["layouts"]}
    for symbol in exports["symbols"]:
        if "abi" not in symbol and "native_value_bindings" in exports:
            continue
        binding = direct_binding(symbol, conventions, doc["control_flow"], target["pointer_width"] // 8, clang, layouts, unwind_abi)
        if binding:
            key, link = binding
            if key in rows:
                raise ValueError(f"ambiguous DCI function {key}")
            rows[key] = link
    base = Path(destination).resolve().parent if destination else Path.cwd()
    try:
        reference = Path(os.path.relpath(path.resolve(), base)).as_posix()
    except ValueError:  # Across Windows volumes, relative paths cannot exist.
        reference = path.resolve().as_posix()
    if any(ord(c) < 32 for c in reference):
        raise ValueError("control character in DCI path")
    bindings = "".join(f"{key}\t{link}\n" for key, link in rows.items())
    Path(output).write_bytes((reference + "\n" + bindings).encode())


if __name__ == "__main__":
    try:
        mode, compiler, *paths = sys.argv[1:]
        if mode in {"record-wrapper", "record-document"}:
            from vyx_records import export
            export(compiler, *paths, mode == "record-document", target_info(compiler)["pointer_width"])
        elif mode == "call-attributes":
            from vyx_records import apply_call_attributes
            apply_call_attributes(*paths)
        elif mode == "unwind-target":
            from vyx_unwind import check_target
            check_target(target_info(compiler), *paths)
        elif mode == "unwind":
            from vyx_unwind import lower
            lower(target_info(compiler), *paths)
        elif mode == "import-unwind":
            from vyx_unwind import check_target
            abi, compiler, *paths = [compiler, *paths]
            target = target_info(compiler)
            check_target(target, abi)
            import_contract(target, *paths, clang=compiler, unwind_abi=abi)
        elif mode == "import":
            import_contract(target_info(compiler), *paths, clang=compiler)
        else:
            raise ValueError("unsupported DCI action")
    except (ValueError, KeyError, OSError, dci_validate.DciValidationError, subprocess.SubprocessError) as error:
        sys.exit(f"vyxc: DCI: {error}")
