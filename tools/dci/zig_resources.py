"""Producer-declared ownership transfers across measured Zig C entry points."""
from copy import deepcopy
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


def bind(exports, width):
    from converter import VYX_RESERVED

    symbols, wrappers = symbol_map(exports), []
    releases = {s["link_name"]: s for s in symbols.values()}
    occupied = {s["name"] for s in exports["symbols"]} | {l["type_name"].split(".")[-1] for l in exports["layouts"]}
    owners = {}
    ptr = {"name": "void", "kind": "primitive", "reference": "pointer", "nullable": True,
           "pointee": {"name": "void", "kind": "primitive", "reference": "value"}}

    def reserve(name):
        if name in occupied or name in VYX_RESERVED or not IDENT.fullmatch(name):
            raise ValueError(f"conflicting Zig resource binding {name}")
        occupied.add(name)
        return name

    # First verify every relation against the original, measured signatures.
    factories = []
    for name, create in symbols.items():
        result = create.get("return") or {}
        lifecycle = result.get("lifecycle")
        if not lifecycle:
            continue
        link = lifecycle["operations"]["release"]["symbol"]
        destroy = releases.get(link)
        check_pair(create, destroy, width)
        if (destroy["params"][0]["ownership"] != "move" or lifecycle.get("ownership_model") != "unique"
                or lifecycle.get("destruction") != "release"):
            raise ValueError("invalid Zig resource lifecycle")
        factories.append((name, create, destroy))
    for name, create, destroy in factories:
        release = destroy["link_name"]
        if release not in owners:
            owner = reserve("Owned_" + destroy["name"])
            destroy["name"] = reserve("_dci_release_" + destroy["name"])
            destroy["native_storage"] = ""
            owners[release] = owner
            destroy["params"][0].update(type=deepcopy(ptr), ownership="copy")
            wrappers += [f"pub struct {owner} {{ handle: rawptr }}", f"impl {owner} {{",
                         "    pub fn as_raw(&self) -> rawptr { return self.handle; }",
                         f"    fn drop(&mut self) -> void {{ {destroy['name']}(self.handle); }}", "}"]
        owner = owners[release]
        nullable = create["return"]["type"].get("nullable")
        create["name"] = reserve("_dci_create_" + name)
        create["native_storage"] = ""
        create["return"] = dict(create["return"], type=deepcopy(ptr), ownership="copy")
        params = ", ".join(f"a{i}: {p['type']['name']}" for i, p in enumerate(create["params"]))
        args = ", ".join(f"a{i}" for i in range(len(create["params"])))
        if name in VYX_RESERVED or not IDENT.fullmatch(name):
            raise ValueError(f"invalid Zig resource factory name {name}")
        wrappers.append(f"pub fn {name}({params}) -> " + (f"Option<{owner}>" if nullable else owner) + " {")
        wrappers.append(f"    let address = {create['name']}({args});")
        value = f"{owner} {{ handle: address }}"
        if nullable:
            wrappers.append("    if (ptr_is_null(address)) { return None; }")
            value = f"Some({value})"
        wrappers.extend((f"    return {value};", "}"))
    return wrappers
