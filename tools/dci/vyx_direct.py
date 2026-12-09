"""Verified scalar Direct bindings for the self-hosted Vyx frontend."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import dcib
import dci_validate
from cpp_toolchains import canonical_target, target_info as describe_triple


SCALARS = {"i32", "u32", "i64", "u64", "f32", "f64"}
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")


def target_info(clang):
    ir = subprocess.check_output([clang, "-x", "c", "-S", "-emit-llvm", "-", "-o", "-"],
                                 input="", text=True)
    triple = re.search(r'^target triple = "([^"]+)"', ir, re.M)[1]
    macros = dict(re.findall(r"^#define (\S+) (\S+)$", subprocess.check_output(
        [clang, "-dM", "-E", "-x", "c", "-"], input="", text=True), re.M))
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


def scalar(value):
    ty = value["type"]
    if (ty.get("kind") != "primitive" or ty.get("reference", "value") != "value"
            or ty["name"] not in SCALARS or value["ownership"] != "copy"
            or ty.get("unsupported_reason")):
        raise ValueError("unsupported DCI parameter or result")
    return ty["name"]


def direct_lowering(lowering, value, index=None):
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
        return lowering.get("passing") == "ignore"
    ty = value["type"]
    size = 4 if ty["name"] in {"i32", "u32", "f32"} else 8
    return (lowering.get("passing") == "direct" and lowering.get("type", ty) == ty
            and lowering.get("size", size) == size)


def direct_binding(symbol, conventions, root_flow):
    abi = symbol["abi"]
    flow = symbol.get("control_flow", {})
    if (symbol["kind"] != "function" or symbol.get("visibility") != "public"
            or symbol.get("linkage") != "external" or symbol.get("owner")
            or abi.get("calling_convention") not in conventions or symbol.get("calling_convention") != abi.get("calling_convention")
            or abi.get("variadic") or abi.get("receiver") or abi.get("hidden_parameters")
            or flow.get("boundary", flow.get("default_boundary", root_flow.get("boundary"))) != "no_unwind"
            or flow.get("boundary_action", "direct") != "direct" or symbol.get("this_adjust", 0) != 0 or flow.get("propagation", {}).get("mode") != "forbidden"
            or flow.get("unwind", "no_unwind") != "no_unwind"):
        return None
    name, link = symbol["name"], symbol["link_name"]
    if not IDENTIFIER.fullmatch(name) or not IDENTIFIER.fullmatch(link):
        return None
    params = symbol["params"]
    lowered = abi.get("parameters", [])
    if len(lowered) != len(params) or any(not direct_lowering(a, v, i) for i, (a, v) in enumerate(zip(lowered, params))):
        return None
    result = symbol["return"]
    if not direct_lowering(abi.get("return"), result):
        return None
    try:
        key = ":".join([name] + [scalar(p) for p in params])
        return key + "->" + (scalar(result) if result else "void"), link
    except ValueError:
        return None


def import_contract(target, source, contract, output, destination=None):
    path = Path(source).parent / contract
    if destination and Path(destination).exists() and path.samefile(destination):
        raise ValueError("output would overwrite DCI contract")
    doc = dcib.decode(path.read_bytes())
    validate(doc)
    measured = dict(doc["target"])
    def abi_triple(triple):
        return re.sub(r"msvc[0-9.]+$", "msvc", canonical_target(triple))
    measured["triple"] = abi_triple(measured["triple"])
    target["triple"] = abi_triple(target["triple"])
    if any(measured.get(k) != target[k] for k in ("triple", "pointer_width", "architecture", "endianness")):
        raise ValueError("DCI contract target mismatch")
    platform = describe_triple(target["triple"])
    for key, allowed in (("abi", {"system", platform.abi_family}),
                         ("abi_family", {platform.abi_family}),
                         ("object_format", {platform.object_format})):
        if key in measured and measured[key] not in allowed:
            raise ValueError(f"DCI contract target mismatch: {key}")
    if ("direct" not in doc["profile"]["consumer_modes"] or doc.get("obligations")
            or doc["profile"].get("obligation_mode") == "required"):
        raise ValueError("DCI contract requires unsupported obligations or calling mode")
    conventions = {"cdecl"}
    if target["architecture"] == "x86_64":
        conventions.add("win64" if "windows" in target["triple"] else "sysv64")
    elif target["architecture"] == "aarch64":
        conventions.add("aapcs64")
    rows = {}
    for symbol in doc["exports"]["symbols"]:
        binding = direct_binding(symbol, conventions, doc["control_flow"])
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
        if mode != "import":
            raise ValueError("unsupported DCI action")
        import_contract(target_info(compiler), *paths)
    except (ValueError, KeyError, OSError, dci_validate.DciValidationError, subprocess.SubprocessError) as error:
        sys.exit(f"vyxc: DCI: {error}")
