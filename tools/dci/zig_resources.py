"""Producer-declared ownership transfers across measured Zig C entry points."""
import re

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
SCALARS = {"i32", "u32", "i64", "u64", "f32", "f64"}


def symbol_map(exports):
    return {s["name"]: s for s in exports["symbols"] if s["kind"] == "function"
            and s["visibility"] == "public" and s["abi"]["calling_convention"] == "c"
            and s["calling_convention"] == "c" and s["linkage"] == "external"
            and not s["abi"].get("variadic") and not s["abi"].get("hidden_parameters")
            and not s.get("owner") and s.get("control_flow", {}).get("unwind") == "no_unwind"}


def check_pair(create, release, width):
    if create is None or release is None or create is release:
        raise ValueError("resource requires separate measured Zig C factory and release functions")
    returned, inputs = create["return"], release["params"]
    if (not returned or returned.get("ownership") != "owned" or len(inputs) != 1 or release["return"]
            or inputs[0]["ownership"] not in {"borrow_mut", "move"}):
        raise ValueError("expected an owned pointer factory and a unary consuming release")
    pointer, accepted = returned["type"], inputs[0]["type"]
    if (any(p.get("reference") != "pointer" or p.get("pointee_const") or p.get("wide") for p in (pointer, accepted))
            or pointer["name"] != accepted["name"] or pointer["kind"] != accepted["kind"]
            or pointer.get("kind") not in {"primitive", "class"}):
        raise ValueError("Zig releaser must consume the factory's mutable pointer type")
    for actual in (create["abi"]["return"], release["abi"]["parameters"][0]):
        if actual["passing"] != "direct" or actual.get("size") != width or actual.get("attributes"):
            raise ValueError("resource requires native-width direct pointer carriers")
    if any(p["type"]["kind"] != "primitive" or p["type"].get("reference") != "value"
           or p["type"]["name"] not in SCALARS or p.get("ownership") != "copy" for p in create["params"]):
        raise ValueError("resource factory requires scalar parameters")


def declare(document, pairs):
    symbols = symbol_map(document["exports"])
    for pair in pairs:
        factory, sep, release = pair.partition("=")
        if not sep or not IDENT.fullmatch(factory) or not IDENT.fullmatch(release):
            raise ValueError("expected Zig resource FACTORY=RELEASE")
        create, destroy = symbols.get(factory), symbols.get(release)
        check_pair(create, destroy, document["target"]["pointer_width"] // 8)
        if "lifecycle" in create["return"]:
            raise ValueError(f"duplicate resource declaration for {factory}")
        destroy["params"][0]["ownership"] = "move"
        create["return"]["lifecycle"] = {"ownership_model": "unique", "copy_semantics": "forbidden",
                                         "move_semantics": "trivial", "destruction": "release",
                                         "operations": {"release": {"symbol": destroy["link_name"]}}}
