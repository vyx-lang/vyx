"""Bind native C++ value objects using the producer's construction and destruction symbols."""
from copy import deepcopy
import hashlib
import re

if __package__:
    from .converter import VYX_RESERVED
else:
    from converter import VYX_RESERVED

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
    convention = "win64" if windows else "sysv64"
    identity = "dci.eh.msvc-cxx.v1" if windows else "dci.eh.itanium-cxx.v1"
    root_flow = document["control_flow"]
    shared = root_flow.get("propagation") == {"mode": "shared_abi", "abi": identity}
    def valid_flow(symbol, *, allow_throw):
        flow = symbol["control_flow"]
        mode = flow.get("boundary", flow.get("default_boundary", root_flow.get("default_boundary")))
        propagation = flow.get("propagation", root_flow["propagation"])
        if mode == "shared_abi":
            if not shared or propagation != root_flow["propagation"]:
                return False
        elif mode != "no_unwind" or propagation.get("mode") != "forbidden":
            return False
        return (flow.get("boundary_action", "direct") == "direct" and
                (flow.get("unwind") == "no_unwind" or
                 (allow_throw and mode == "shared_abi" and flow.get("unwind") == "may_unwind")))
    layouts = {v["type_name"]: v for v in original["layouts"] if v.get("lifecycle", {}).get("destruction") == "operation"}
    def owner(v):
        if v and v["type"].get("reference", "value") == "value" and v["type"]["kind"] == "class":
            name = v["type"]["name"]
            if name in layouts:
                return name
        return None
    functions = [s for s in original["symbols"] if s["kind"] == "function" and not s.get("owner")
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
    bindings = exports["native_value_bindings"] = {}
    physical = {}
    def entry(link, args, result, out=None):
        if not LINK.fullmatch(link):
            raise ValueError("invalid native lifecycle symbol")
        signature = (args, result, out)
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
                                   "return":value(result),"linkage":"external"})
        key = ":".join([name, *args]) + "->" + result
        def mlir(t):
            return {"rawptr":"!llvm.ptr","void":"()","u32":"i32","u64":"i64"}.get(t,t)
        types = [mlir(t) for t in args]
        decl = list(types)
        if out:
            decl[0] += f" {{llvm.sret = !llvm.array<{out['size']} x i8>, llvm.align = {out['alignment']} : i64}}"
        ret = mlir(result)
        suffix = "" if result == "void" else " -> " + ret
        operands = [f"%a{i}" for i in range(len(args))]
        formals = ", ".join(n + ": " + t for n,t in zip(operands,types))
        code = [f'  func.func private @"{link}"({", ".join(decl)}){suffix}',
                f'  func.func @{name}({formals}){suffix} attributes {{llvm.linkage = #llvm.linkage<linkonce_odr>}} {{',
                "    " + ("%r = " if suffix else "") + f'func.call @"{link}"({", ".join(operands)}) : ({", ".join(types)}) -> {ret}',
                "    func.return" + (" %r : "+ret if suffix else ""), "  }"]
        if out:
            code.insert(0,"// vyx-dci-call-extensions")
        bindings[key] = name + "\t" + ("\n".join(code)+"\n").replace("\n","\x1e")
        return name
    alloc, free = ("_aligned_malloc", "_aligned_free") if windows else ("aligned_alloc", "free")
    api.append(f'extern "C" {{ fn {alloc}(a:usize,b:usize)->rawptr; fn {free}(p:rawptr)->void; fn abort()->void; }}')
    def operation(name, action):
        lifecycle = layouts[name]["lifecycle"]
        semantics = {"copy_construct": "copy_semantics", "move_construct": "move_semantics", "destroy": "destruction"}
        if lifecycle.get(semantics[action]) != "operation":
            raise ValueError(f"{name} does not allow {action} through a native operation")
        op = lifecycle[action]
        constructor = action != "destroy"
        matches = [s for s in original["symbols"] if s.get("owner") == name and s["link_name"] == op.get("link_name")
                   and s["kind"] == ("constructor" if constructor else "destructor") and s["visibility"] == "public"]
        if not (op.get("available") and op.get("accessible") and op.get("execution")=="direct"
                and not op.get("deleted") and len(matches) == 1 and valid_flow(matches[0], allow_throw=constructor)
                and matches[0]["control_flow"]["unwind"] == op.get("unwind")):
            raise ValueError(f"{name} requires a verified {action} with a compatible exception boundary")
        sym = matches[0]
        abi = sym["abi"]
        receiver = abi.get("receiver") or {}
        pointer = {"kind": "class", "name": name, "reference": "pointer"}
        result = pointer if constructor and windows else {"kind": "primitive", "name": "void"}
        layout = layouts[name]
        virtual_bases = (layout.get("traits", {}).get("has_virtual_bases")
                         or layout.get("virtual_base_table_pointer_offsets")
                         or any(base.get("is_virtual") for base in layout.get("bases", [])))
        most_derived = bool(windows and virtual_bases and constructor)
        expected_hidden = [{
            "role": "most_derived", "passing": "direct",
            "type": {"name": "i32", "kind": "primitive", "reference": "value"},
            "position": 2, "value": 1,
        }] if most_derived else []
        if abi.get("hidden_parameters", []) != expected_hidden:
            raise ValueError(f"{name} has an incompatible {action} hidden parameter plan")
        # The Vyx owner holds storage for the exact complete object. An entry for
        # a base subobject or a deleting destructor has different responsibilities.
        if layout.get("bases") or layout.get("has_vtable") or sym.get("is_virtual"):
            link = sym["link_name"]
            if windows:
                if constructor:
                    complete = link.startswith(f"??0{name}@@")
                elif virtual_bases:
                    complete = link == f"??_D{name}@@QEAAXXZ"
                else:
                    complete = link in {f"??1{name}@@UEAA@XZ", f"??1{name}@@QEAA@XZ"}
            else:
                prefix = f"_ZN{len(name)}{name}"
                complete = link.startswith(prefix + "C1E") if constructor else link == prefix + "D1Ev"
            if not complete:
                raise ValueError(f"{name} requires a complete-object {action} entry")
        if (sym.get("this_adjust", 0) != 0 or receiver.get("this_adjust", 0) != 0
                or receiver.get("passing") != "direct" or receiver.get("type") != pointer
                or receiver.get("ownership") != "borrow_mut"
                or abi["return"] != {"passing": "direct", "type": result}
                or abi.get("variadic") or sym["calling_convention"] not in {convention, "c", "cdecl"}
                or abi["calling_convention"] != sym["calling_convention"] or sym["linkage"] != "external"
                or (constructor and sym.get("is_virtual")) or len(sym["params"]) != int(constructor)
                or len(abi["parameters"]) != int(constructor)):
            raise ValueError(f"{name} has an unsupported {action} signature")
        if constructor:
            ty = sym["params"][0]["type"]
            ref = "rvalue" if action == "move_construct" else "lvalue"
            plan = abi["parameters"][0]
            if (ty["name"] != name or ty.get("reference") != "reference" or ty.get("reference_kind") != ref
                    or ty.get("kind") != "class" or ty.get("pointee_const") != (action == "copy_construct")
                    or plan["passing"] != "direct" or plan.get("index", 0) != 0 or plan["type"] != ty
                    or plan.get("attributes") or plan.get("registers")):
                raise ValueError(f"{name} has a mismatched {action} source")
        args = ["rawptr", "rawptr"] if constructor else ["rawptr"]
        if most_derived:
            args.append("i32")
        link = entry(op["link_name"], args, "rawptr" if constructor and windows else "void")
        return link, most_derived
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
        if (not IDENT.fullmatch(name) or name in VYX_RESERVED or abi.get("variadic") or abi.get("hidden_parameters")
                or abi.get("receiver") or s.get("this_adjust", 0)
                or s["visibility"]!="public" or s.get("linkage")!="external"
                or abi["calling_convention"]!=s["calling_convention"] or s["calling_convention"] not in {convention,"cdecl","c"}
                or not valid_flow(s, allow_throw=True)):
            raise ValueError("unsupported native value function: "+name)
        args, params, operands, statements, transfers = [], [], [], [], []
        def check_plan(plan, ty, mode, val):
            if (plan["passing"]!=mode or plan.get("size")!=layouts[ty]["size"] or plan.get("alignment")!=layouts[ty]["alignment"]
                    or plan.get("type")!=val["type"] or plan.get("attributes") or plan.get("registers")):
                raise ValueError("native value ABI mismatch: "+ty)
        ret = owner(s.get("return"))
        if ret:
            check_plan(abi["return"],ret,"sret",s["return"])
            if s["return"]["ownership"] not in {"owned","move","copy"}:
                raise ValueError("invalid native value result ownership")
            statements.append(f"var result = storage_{ret}();")
            args.append("rawptr"); operands.append("result.storage")
        native_result = "void" if ret else scalar(s.get("return"))
        if not ret:
            ty = s["return"]["type"] if s.get("return") else {"kind": "primitive", "name": "void"}
            if abi["return"] != {"passing": "direct", "type": ty}:
                raise ValueError("unsupported native scalar result ABI")
        for i,(v,plan) in enumerate(zip(s["params"],abi["parameters"],strict=True)):
            if plan.get("index", i) != i:
                raise ValueError("native parameter order mismatch")
            ty = owner(v)
            if ty:
                check_plan(plan,ty,"indirect",v)
                if v["ownership"] not in {"move","copy"}:
                    raise ValueError("invalid native value parameter ownership")
                move = v["ownership"]=="move"
                ctor, most_derived = operation(ty,"move_construct" if move else "copy_construct")
                flag = ",1" if most_derived else ""
                params.append(f"a{i}: " + (ty if move else "&"+ty))
                statements += [f"var temp{i} = storage_{ty}();",f"{ctor}(temp{i}.storage,a{i}.storage{flag});"]
                statements.append(f"temp{i}.initialized = true;")
                if windows:
                    transfers.append(f"temp{i}.initialized = false;")
                args.append("rawptr"); operands.append(f"temp{i}.storage")
            else:
                t = scalar(v)
                if (plan["passing"] != "direct" or plan.get("attributes") or plan.get("registers")
                        or plan.get("type") != v["type"] or plan.get("size", int(t[1:]) // 8) != int(t[1:]) // 8):
                    raise ValueError("unsupported native scalar passing")
                args.append(t); params.append(f"a{i}:{t}"); operands.append(f"a{i}")
        op = entry(s["link_name"],args,native_result,layouts[ret] if ret else None)
        call = op+"("+",".join(operands)+");"
        statements.extend(transfers)
        statements.append(("return " if native_result!="void" else "")+call)
        if ret:
            statements.extend(["result.initialized = true;","return result;"])
        api.append(f"pub fn {name}({', '.join(params)}) -> {ret or native_result} {{ "+" ".join(statements)+" }")
    return exports
