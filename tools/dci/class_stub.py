"""Generate Vyx owners and compile their C++ object adapter on the producer ABI."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from . import dcib, dci_validate
    from .cpp_toolchains import canonical_target, target_info
    from .converter import VYX_RESERVED
else:
    import dcib
    import dci_validate
    from cpp_toolchains import canonical_target, target_info
    from converter import VYX_RESERVED

# Use the producer's spelled C++ type for overload resolution, and a fixed
# width C ABI for the bridge. Only lossless scalar conversions are admitted.
SCALARS = {"i32": "int32_t", "u32": "uint32_t", "i64": "int64_t",
           "u64": "uint64_t", "f32": "float", "f64": "double"}


def identifier(name):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
        raise ValueError(f"unsupported identifier: {name!r}")
    return name


def scalar(value):
    if value is None:
        return "void", "void", "void"
    ty = value["type"]
    name = ty.get("name")
    if (name not in SCALARS or ty.get("reference", "value") != "value"
            or value["ownership"] != "copy" or ty.get("kind") != "primitive"):
        raise ValueError(f"unsupported class bridge value: {ty}")
    native = ty.get("canonical_cpp_type", ty.get("cpp_type", SCALARS[name]))
    if not re.fullmatch(r"(?:unsigned |signed )?(?:long long|long|int|double|float)|u?int(?:32|64)_t", native):
        raise ValueError(f"unsupported native scalar: {native}")
    return name, SCALARS[name], native


def generate(doc, module, classes, overrides, resources, header, prefix):
    layouts = {row["type_name"]: row for row in doc["exports"]["layouts"]}
    symbols = doc["exports"]["symbols"]
    cpp = ['#include <cstdint>', '#include <cstdlib>', '#include <new>',
           '#include <type_traits>', '#include ' + json.dumps(header.as_posix())]
    imports, api = [], []
    index = 0

    def bridge(params, result, body):
        nonlocal index
        index += 1
        symbol = f"{prefix}_{index}"
        result_type = {"rawptr": "void*", "void": "void", **SCALARS}[result]
        cpp.append(f'extern "C" {result_type} {symbol}(' +
                   ", ".join(f"{ty} {arg}" for arg, _, ty in params) + ") noexcept { " + body + " }")
        imports.append(f"fn {symbol}(" + ", ".join(f"{arg}: {ty}" for arg, ty, _ in params)
                       + f") -> {result};")
        return symbol

    used = set()
    for name in classes:
        identifier(name)
        layout = layouts.get(name)
        if not layout or name in VYX_RESERVED:
            raise ValueError(f"missing representable class {name}")
        life = layout["lifecycle"]
        destroy = life.get("destroy", {})
        if not (destroy.get("available") and destroy.get("accessible") and destroy.get("unwind") == "no_unwind"):
            raise ValueError(f"{name} needs an accessible noexcept destructor")
        cpp.append(f'static_assert(sizeof({name}) == {layout["size"]} && alignof({name}) == {layout["alignment"]});')
        cpp.append(f'static_assert(std::is_nothrow_destructible_v<{name}>);')
        release = resources.get(name)
        destroy_body = f"delete static_cast<{name}*>(p);"
        if release:
            candidates = [s for s in symbols if s["name"] == release and s["kind"] == "function"
                          and s["visibility"] == "public" and not s.get("owner") and s["return"] is None
                          and len(s["params"]) == 1 and s["params"][0]["ownership"] == "move"
                          and s["params"][0]["type"]["name"] == name
                          and s["params"][0]["type"]["reference"] == "pointer"
                          and s["control_flow"]["unwind"] == "no_unwind" and not s["abi"].get("variadic")]
            if len(candidates) != 1:
                raise ValueError(f"{release} must be a measured noexcept consuming release of {name}")
            op = life.get("operations", {}).get("release", {}).get("symbol")
            if op and op not in (release, candidates[0]["link_name"]):
                raise ValueError("resource releaser conflicts with lifecycle contract")
            destroy_body = f"static_assert(noexcept({release}(static_cast<{name}*>(p)))); {release}(static_cast<{name}*>(p));"
        delete = bridge([("p", "rawptr", "void*")], "void", destroy_body)
        api += [f"pub struct {name} {{ handle: rawptr, live: bool }}", f"impl {name} {{",
                f"fn drop(&mut self) -> void {{ if (self.live) {{ {delete}(self.handle); }} }}"]
        ancestors = [name]
        for owner in ancestors:
            identifier(owner)
            for base in layouts[owner].get("bases", []):
                if base["visibility"] == "public" and base["type_name"] not in ancestors:
                    ancestors.append(base["type_name"])
        methods = set()
        constructors, callbacks = [], []
        for owner in ancestors:
            for s in symbols:
                if s.get("owner") != owner or s["visibility"] != "public":
                    continue
                if s["kind"] == "constructor" and owner == name and not release:
                    constructors.append(s)
                if s["kind"] != "method" or s.get("is_static"):
                    continue
                method = identifier(s["member_name"])
                if method in VYX_RESERVED or method == "drop":
                    raise ValueError(f"reserved method name {name}.{method}")
                if s["control_flow"].get("unwind") != "no_unwind" or s["abi"].get("variadic"):
                    raise ValueError(f"unsupported method control flow: {name}.{method}")
                types = [scalar(v) for v in s["params"]]
                signature = (method, tuple(t[0] for t in types), s.get("is_const", False))
                if signature in methods:
                    continue
                methods.add(signature)
                ret, cret, native_ret = scalar(s["return"])
                args = [(f"a{i}", t, ct) for i, (t, ct, _) in enumerate(types)]
                actuals = ", ".join(f"static_cast<{t[2]}>(a{i})" for i, t in enumerate(types))
                receiver = "const " if s.get("is_const") else ""
                invoke = f"static_cast<{receiver}{owner}*>(static_cast<{name}*>(p))->{method}({actuals})"
                sym = bridge([("p", "rawptr", "void*")] + args, ret,
                             f"static_assert(noexcept({invoke})); return {invoke};")
                params = ["&self" if receiver else "&mut self"] + [f"{a}: {t}" for a,t,_ in args]
                call = f"{sym}(" + ", ".join(["self.handle"] + [a for a,_,_ in args]) + ")"
                api.append(f"pub fn {method}(" + ", ".join(params) + f") -> {ret} {{ " +
                           ("" if ret == "void" else "return ") + call + "; }")
                key = f"{name}.{method}"
                if key in overrides:
                    if key in used or not s.get("is_virtual") or s.get("is_final") or layout["traits"].get("final"):
                        raise ValueError(f"ambiguous or non-overridable {key}")
                    used.add(key)
                    callback = overrides[key]
                    cpp.append(f'extern "C" {cret} {callback}(' + ", ".join(t[1] for t in types) + ") noexcept;")
                    callbacks.append(f"{native_ret} {method}(" + ", ".join(f"{t[2]} a{i}" for i,t in enumerate(types)) +
                                     f") {receiver}noexcept override {{ return {callback}(" +
                                     ", ".join(a for a,_,_ in args) + "); }")
        api.append("}")
        subclass = f"{prefix}_{name}"
        if callbacks:
            cpp.append(f"static_assert(std::has_virtual_destructor_v<{name}>);")
            cpp.append(f"struct {subclass} final : {name} {{ using {name}::{name}; " +
                       " ".join(callbacks) + " };")
        for s in constructors:
            if s["control_flow"].get("unwind") != "no_unwind" or s["abi"].get("variadic"):
                continue
            types = [scalar(v) for v in s["params"]]
            args = [(f"a{i}", t, ct) for i, (t,ct,_) in enumerate(types)]
            actuals = ", ".join(f"static_cast<{t[2]}>(a{i})" for i,t in enumerate(types))
            targets = [] if layout["traits"].get("abstract") else [(name, "new_")]
            if callbacks:
                targets.append((subclass, "override_"))
            for target, factory in targets:
                sym = bridge(args, "rawptr", f"static_assert(noexcept({target}({actuals}))); " +
                             f"return static_cast<{name}*>(new {target}({actuals}));")
                api.append(f"pub fn {factory}{name}(" + ", ".join(f"{a}: {t}" for a,t,_ in args) +
                           f") -> {name} {{ return {name} {{ handle: {sym}(" + ", ".join(a for a,_,_ in args) + "), live: true }; }")
        if release:
            # Every admitted producer and consumer is in this contract and
            # uses its release domain. No allocator is guessed from T*.
            api.append(f"pub enum Maybe{name} {{ Some({name}), None }}")
            present = bridge([("p", "rawptr", "void*")], "i32", "return p != nullptr;")
            for s in symbols:
                if s["kind"] != "function" or s.get("owner") or s["visibility"] != "public":
                    continue
                if s["control_flow"]["unwind"] != "no_unwind" or s["abi"].get("variadic"):
                    continue
                result = s["return"]
                factory = (result and result["type"]["name"] == name and result["type"].get("reference") == "pointer"
                           and result["ownership"] in ("move", "owned") and not result["type"].get("pointee_const"))
                inputs = [p for p in s["params"] if p["type"]["name"] == name and p["type"].get("reference") == "pointer"
                          and p["ownership"] == "move"]
                if not (factory or inputs):
                    continue
                spelling = identifier(s["name"])
                args, formal, actual, call_args, setup = [], [], [], [], []
                for i, param in enumerate(s["params"]):
                    arg = f"a{i}"
                    if param in inputs:
                        args.append((arg, "rawptr", "void*")); formal.append(f"{arg}: {name}")
                        actual.append(f"static_cast<{name}*>({arg})")
                        setup.append(f"var moved{i} = own {arg}; moved{i}.live = false;")
                        call_args.append(f"moved{i}.handle")
                    else:
                        typ, ct, native = scalar(param)
                        args.append((arg,typ,ct)); formal.append(f"{arg}: {typ}")
                        actual.append(f"static_cast<{native}>({arg})"); call_args.append(arg)
                target_call = f"{spelling}(" + ", ".join(actual) + ")"
                ret = "rawptr" if factory else scalar(result)[0]
                sym = bridge(args, ret, f"static_assert(noexcept({target_call})); return {target_call};")
                call = f"{sym}(" + ", ".join(call_args) + ")"
                if factory:
                    ret = f"Maybe{name}"
                    setup.extend([f"let p = {call};", f"if ({present}(p) == 0) {{ return {ret}::None; }}",
                                  f"return {ret}::Some({name} {{ handle: p, live: true }});"])
                else:
                    setup.append(("" if ret == "void" else "return ") + call + ";")
                api.append(f"pub fn {spelling}(" + ", ".join(formal) + f") -> {ret} {{ " + " ".join(setup) + " }")
    if set(overrides) != used:
        raise ValueError(f"unresolved overrides: {sorted(set(overrides)-used)}")
    return ("\n".join(cpp) + "\n", f'module {module};\nextern "C" {{\n' +
            "\n".join(imports) + "\n}\n" + "\n".join(api) + "\n")


def build(args):
    contract, header = Path(args.contract).resolve(), Path(args.header).resolve(strict=True)
    for component in args.module.split("."):
        identifier(component)
    if any(c in str(header) for c in '"\r\n'):
        raise ValueError("unsupported header path")
    blob = contract.read_bytes()
    doc = dcib.decode(blob)
    schema = json.loads((Path(__file__).parent / "schema/dci-1.0.schema.json").read_text(encoding="utf8"))
    errors = dci_validate.schema_errors(schema, doc) or dci_validate.semantic_errors(doc, strict=True)
    if errors:
        raise ValueError("\n".join(errors))
    if (doc.get("source", {}).get("language") != "cpp" or "stub" not in doc["profile"]["consumer_modes"]
            or doc.get("obligations") or doc["profile"].get("obligation_mode") == "required"):
        raise ValueError("expected a C++ Stub contract with no unresolved obligations")
    triple = subprocess.check_output([args.compiler, "-dumpmachine"], text=True).strip()
    def normalize(triple):
        return re.sub(r"msvc[0-9.]+$", "msvc", canonical_target(triple))
    target = target_info(triple)
    if (normalize(triple) != normalize(doc["target"]["triple"])
            or doc["target"]["object_format"] != target.object_format
            or doc["target"].get("abi_family") != target.abi_family):
        raise ValueError("class bridge target mismatch")
    overrides = {}
    for pair in args.override:
        key, sep, callback = pair.partition("=")
        if not sep or key in overrides:
            raise ValueError("expected unique Class.method=callback")
        overrides[key] = identifier(callback)
    resources = {}
    for pair in args.resource:
        key, sep, release = pair.partition("=")
        if not sep or key not in args.classes or key in resources:
            raise ValueError("expected unique selected Class=release")
        resources[key] = identifier(release)
    config = json.dumps([args.module, args.classes, sorted(overrides.items()), sorted(resources.items())]).encode()
    prefix = "vyxdci_" + hashlib.sha256(blob + config).hexdigest()[:24]
    cpp, vyx = generate(doc,args.module,args.classes,overrides,resources,header,prefix)
    directory = Path(args.output_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    stem = args.module
    # Embed the producer bridge's identity in the object filename so an
    # interrupted regeneration cannot silently relink an older module.
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        tmp = Path(tmp)
        source, obj = tmp/"bridge.cpp", tmp/"bridge.o"
        source.write_text(cpp, encoding="utf8")
        subprocess.run([args.compiler, "-std=c++17", "-c", source, "-o", obj], check=True)
        interface = tmp/"module.vyx"
        interface.write_text(vyx, encoding="utf8")
        obj.replace(directory/(prefix+".o"))
        interface.replace(directory/(stem+".vyx"))
    print(directory/(prefix+".o"))
    return 0

