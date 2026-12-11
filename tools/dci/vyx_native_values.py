"""Render native value owners using the producer's lifecycle operations."""
from copy import deepcopy
import hashlib
import re

if __package__:
    from .converter import VYX_RESERVED
    from .cpp_operators import operator_name
else:
    from converter import VYX_RESERVED
    from cpp_operators import operator_name

IDENT = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
LINK = re.compile(r"[a-zA-Z_?$][a-zA-Z0-9_?$@.]*")
SCALARS = {"i32", "u32", "i64", "u64", "f32", "f64"}
PTR = {"name": "void", "kind": "primitive", "nullable": True, "reference": "pointer",
       "pointee": {"name": "void", "kind": "primitive", "reference": "value"}}


def scalar(v):
    if not v:
        return "void"
    ty = v["type"]
    if (ty["kind"] == "primitive" and ty.get("reference", "value") == "value" and ty["name"] in SCALARS
            and v["ownership"] == "copy" and not ty.get("unsupported_reason")):
        return ty["name"]
    raise ValueError("unsupported native value companion parameter")


def bind(document):
    original = document["exports"]
    target = document["target"]
    if target["architecture"] != "x86_64" or target.get("abi_family") not in {"msvc", "itanium"}:
        return original
    windows = target["abi_family"] == "msvc"
    layouts = {v["type_name"]: v for v in original["layouts"] if v.get("lifecycle", {}).get("destruction") == "operation"}
    def owner(v):
        if v and v["type"].get("reference", "value") == "value" and v["type"]["kind"] in {"class", "record"}:
            name = v["type"]["name"]
            if name in layouts:
                return name
        return None
    functions = [s for s in original["symbols"] if s["kind"] == "function" and not s.get("owner")
                 and not operator_name(s.get("member_name") or s["name"])
                 and any(owner(v) for v in [*s["params"], s.get("return")])]
    if not functions:
        return original
    selected = {owner(v) for s in functions for v in [*s["params"], s.get("return")] if owner(v)}
    # A complete-object wrapper does not project its base subobjects into Vyx.
    # Keep bases used elsewhere in the contract, including dependencies of
    # other layouts and free functions.
    all_layouts = {layout["type_name"]: layout for layout in original["layouts"]}
    def base_names(layout):
        return (base["type_name"] for base in layout.get("bases", []))

    def dependencies(layout):
        yield from base_names(layout)
        for field in layout.get("fields", []):
            yield field["type"].get("name")

    def closure(roots, edges):
        pending = list(roots)
        seen = set()
        while pending:
            name = pending.pop()
            if name in seen or name not in all_layouts:
                continue
            seen.add(name)
            pending.extend(edges(all_layouts[name]))
        return seen

    ancestors = closure(selected, base_names)
    independent = set(all_layouts) - ancestors
    method_owners = {s.get("owner") for s in original["symbols"]}
    independent.update(name for name in ancestors if all_layouts[name].get("is_pod") and name not in method_owners)
    for symbol in original["symbols"]:
        if symbol in functions or symbol.get("owner") in ancestors:
            continue
        for value in [*symbol["params"], symbol.get("return")]:
            if value:
                independent.add(value["type"].get("name"))
    opaque = selected | (ancestors - closure(independent, dependencies))
    exports = deepcopy(original)
    exports["layouts"] = [layout for layout in exports["layouts"] if layout["type_name"] not in opaque]
    exports["symbols"] = [s for s in exports["symbols"] if s.get("owner") not in opaque and s not in functions]
    api = exports["vyx_wrappers"] = []
    physical = {}
    def entry(link, args, result, storage, extra=()):
        if not LINK.fullmatch(link):
            raise ValueError("invalid native lifecycle symbol")
        shape = "".join(f"{name}:{layouts[name]['size']}:{layouts[name]['alignment']};" for name in storage)
        shape += "".join(extra)
        signature = (args, result, shape)
        if link in physical and physical[link] != signature:
            raise ValueError("conflicting native lifecycle signatures")
        name = "vyx_dci_" + hashlib.sha256(link.encode()).hexdigest()[:24]
        if link in physical:
            return name
        physical[link] = signature
        def value(ty):
            if ty == "void":
                return None
            return {"type": PTR if ty == "rawptr" else {"kind":"primitive","name":ty,"reference":"value"}, "ownership":"copy"}
        params = [dict(value(ty), name=f"a{i}") for i, ty in enumerate(args)]
        exports["symbols"].append({"kind":"function","name":name,"link_name":link,"visibility":"public","params":params,
                                   "return":value(result),"linkage":"external","native_storage":shape})
        return name
    alloc, free = ("_aligned_malloc", "_aligned_free") if windows else ("aligned_alloc", "free")
    api.append(f'extern "C" {{ fn {alloc}(a:usize,b:usize)->rawptr; fn {free}(p:rawptr)->void; fn abort()->void; }}')
    def operation(name, action):
        lifecycle = layouts[name]["lifecycle"]
        semantics = {"copy": "copy_semantics", "move": "move_semantics", "destroy": "destruction"}
        if lifecycle.get(semantics[action]) != "operation":
            raise ValueError(f"{name} does not allow {action} through a native operation")
        op = lifecycle["operations"][action]
        constructor = action != "destroy"
        matches = [s for s in original["symbols"] if s.get("owner") == name and s["link_name"] == op.get("symbol")
                   and s["kind"] == ("constructor" if constructor else "destructor") and s["visibility"] == "public"]
        if op.get("availability") != "required" or op.get("requires_stub") or len(matches) != 1:
            raise ValueError(f"{name} requires an exported {action} operation")
        sym = matches[0]
        abi = sym["abi"]
        layout = layouts[name]
        if (layout.get("bases") or layout.get("has_vtable")) and abi["receiver"].get("object_scope") != "complete":
            raise ValueError(f"{name} lacks a complete-object entry; regenerate with the C++ Adapter")
        result = abi["return"].get("type") or {"name": "void"}
        args = ["rawptr", "rawptr"] if constructor else ["rawptr"]
        constants, checks = [], []
        for hidden in abi.get("hidden_parameters", []):
            if (hidden["position"] != len(args) or hidden["type"]["name"] != "i32"
                    or type(hidden.get("value")) is not int):
                raise ValueError(f"{name} has an unsupported constant ABI parameter")
            constants.append(str(hidden["value"]))
            checks.append(f"#{len(args)}={hidden['value']};")
            args.append("i32")
        ret = "rawptr" if result.get("reference") == "pointer" else result["name"]
        return entry(op["symbol"], args, ret, [name], checks), constants
    for name in sorted(selected):
        layout = layouts[name]
        if (not IDENT.fullmatch(name) or name in VYX_RESERVED
                or layout.get("lifecycle", {}).get("ownership_model") != "value"):
            raise ValueError("unsupported native value class: "+name)
        n, align = layout["size"], layout["alignment"]
        if not (n > 0 and align > 0 and align & (align-1) == 0 and n % align == 0):
            raise ValueError("invalid native value layout")
        align = max(8,align)
        size = (n+align-1)//align*align
        allocation = f"{size},{align}" if windows else f"{align},{size}"
        destroy, _ = operation(name,"destroy")
        api += [f"pub struct {name} {{ storage:rawptr, initialized:bool }}",
                f"impl {name} {{ fn drop(&mut self)->void {{ if (self.initialized) {{ {destroy}(self.storage); }} {free}(self.storage); }} }}",
                f"fn storage_{name}()->{name} {{ let p = {alloc}({allocation}); if (ptr_is_null(p)) {{ abort(); }} return {name} {{ storage:p, initialized:false }}; }}"]
    for s in functions:
        abi = s["abi"]
        name = s["name"]
        if not IDENT.fullmatch(name) or name in VYX_RESERVED or s["visibility"] != "public":
            raise ValueError("unsupported native value function: "+name)
        args, params, operands, statements, transfers, storage, checks = [], [], [], [], [], [], []
        ret = owner(s.get("return"))
        if ret:
            statements.append(f"var result = storage_{ret}();")
            args.append("rawptr"); operands.append("result.storage")
            storage.append(ret)
        native_result = "void" if ret else scalar(s.get("return"))
        for i,(v,plan) in enumerate(zip(s["params"],abi["parameters"],strict=True)):
            ty = owner(v)
            if ty:
                move = v["ownership"]=="move"
                ctor, constants = operation(ty, "move" if move else "copy")
                cleanup = plan.get("cleanup")
                if cleanup not in {"caller", "callee"}:
                    raise ValueError(f"{ty} lacks an argument cleanup contract; regenerate with the C++ Adapter")
                checks.append(f"@{i}={cleanup};")
                params.append(f"a{i}: " + (ty if move else "&"+ty))
                operands_for_ctor = [f"temp{i}.storage", f"a{i}.storage", *constants]
                statements += [f"var temp{i} = storage_{ty}();", f"{ctor}({','.join(operands_for_ctor)});"]
                statements.append(f"temp{i}.initialized = true;")
                if cleanup == "callee":
                    transfers.append(f"temp{i}.initialized = false;")
                args.append("rawptr"); operands.append(f"temp{i}.storage")
                storage.append(ty)
            else:
                t = scalar(v)
                args.append(t); params.append(f"a{i}:{t}"); operands.append(f"a{i}")
        op = entry(s["link_name"], args, native_result, storage, checks)
        call = op+"("+",".join(operands)+");"
        statements.extend(transfers)
        statements.append(("return " if native_result!="void" else "")+call)
        if ret:
            statements.extend(["result.initialized = true;","return result;"])
        api.append(f"pub fn {name}({', '.join(params)}) -> {ret or native_result} {{ "+" ".join(statements)+" }")
    return exports
