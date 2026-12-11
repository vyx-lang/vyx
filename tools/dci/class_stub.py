"""Generate Vyx owners and compile their C++ object adapter on the producer ABI."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __package__:
    from . import dcib, dci_validate
    from .cpp_operators import ASSIGNMENTS, COMPARISONS, ORDERING_TYPES, UPDATES, method_name, operator_name
    from .cpp_toolchains import canonical_target, target_info
    from .converter import VYX_RESERVED
    from .stub_callbacks import CallbackMethod, callback_trait
else:
    import dcib
    import dci_validate
    from cpp_operators import ASSIGNMENTS, COMPARISONS, ORDERING_TYPES, UPDATES, method_name, operator_name
    from cpp_toolchains import canonical_target, target_info
    from converter import VYX_RESERVED
    from stub_callbacks import CallbackMethod, callback_trait

# Use the producer's spelled C++ type for overload resolution, and a fixed
# width C ABI for the bridge. Only lossless scalar conversions are admitted.
SCALARS = {"i32": "int32_t", "u32": "uint32_t", "i64": "int64_t",
           "u64": "uint64_t", "f32": "float", "f64": "double",
           "isize": "intptr_t", "usize": "uintptr_t"}
SMALL_SCALARS = {"bool", "i8", "u8", "i16", "u16"}
NATIVE_SCALAR = re.compile(
    r"(?:unsigned |signed )?(?:(?:long long|long|short)(?: int)?|int|char)"
    r"|(?:std::)?(?:u?int(?:8|16|32|64|ptr)_t|size_t|ptrdiff_t)|bool|float|double"
)


def identifier(name):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
        raise ValueError(f"unsupported identifier: {name!r}")
    return name


def class_name(qualified):
    return [identifier(part) for part in qualified.split("::")][-1]


def record_name(value):
    return value["type"]["name"].replace(".", "::")


def public_ancestors(name, layouts):
    names = [name]
    for owner in names:
        for base in layouts[owner].get("bases", []):
            if base["visibility"] == "public" and base["type_name"] not in names:
                names.append(base["type_name"])
    return names


def scalar(value):
    if value is None:
        return "void", "void", "void"
    ty = value["type"]
    name = ty.get("name")
    if (name not in SCALARS or ty.get("reference", "value") != "value"
            or value["ownership"] != "copy" or ty.get("kind") != "primitive"):
        raise ValueError(f"unsupported class bridge value: {ty}")
    native = ty.get("canonical_cpp_type", ty.get("cpp_type", SCALARS[name]))
    if not NATIVE_SCALAR.fullmatch(native):
        raise ValueError(f"unsupported native scalar: {native}")
    return name, SCALARS[name], native


@dataclass(frozen=True)
class OperatorType:
    vyx: str
    native: str
    record: bool = False


def operator_type(value, classes):
    if value is None:
        return OperatorType("void", "void")
    ty = value["type"]
    name = ty["name"]
    if ty["kind"] == "primitive" and name == "void" and ty.get("reference") == "pointer":
        return OperatorType("void", "void")
    if ty["kind"] == "class":
        native = record_name(value)
        if native in classes:
            return OperatorType(classes[native], native, record=True)
    if ty["kind"] == "primitive" and (name in SCALARS or name in SMALL_SCALARS):
        native = ty.get("pointee", ty)
        spelling = native.get("canonical_cpp_type") or native.get("cpp_type") or ty.get("cpp_type", "")
        spelling = " ".join(re.sub(r"\bconst\b", "", spelling).rstrip("*& ").split())
        if NATIVE_SCALAR.fullmatch(spelling):
            return OperatorType(name, spelling)
    raise ValueError(f"operator type {name!r} has no value mapping or selected class owner")


def operator_reference(ty):
    ref = ty.get("reference", "value")
    if ref == "value":
        return ""
    if ref == "reference" and ty.get("reference_kind") == "lvalue" and "volatile" not in ty.get("cpp_type", "").split():
        return "const " if ty.get("pointee_const") else "mutable"
    raise ValueError("operator parameter or result requires an lvalue reference or a value")


@dataclass(frozen=True)
class OperatorOperand:
    formal: str
    bridge_type: str
    c_type: str
    native_type: str
    into_bridge: str
    into_native: str


def operator_operand(value, classes, formal, native_arg):
    ty = operator_type(value, classes)
    ref = operator_reference(value["type"])
    ownership = value["ownership"]
    if ref and ownership != ("borrow_mut" if ref == "mutable" else "borrow"):
        raise ValueError("operator reference ownership differs from its C++ type")
    if not ref and ownership != "copy":
        raise ValueError("operator operands by value require a copy contract")
    if ref or ty.record:
        qualifier = "" if ref == "mutable" else "const "
        address = f"{formal}.handle" if ty.record else f"ptr_from_ref({formal}) as rawptr"
        cpp_arg = f"*static_cast<{qualifier}{ty.native}*>({native_arg})"
        cpp_type = f"{qualifier}{ty.native}&" if ref else ty.native
        return OperatorOperand(("&mut " if ref == "mutable" else "&") + ty.vyx, "rawptr", "void*",
                               cpp_type, address, cpp_arg)
    carrier = "i32" if ty.vyx in SMALL_SCALARS else ty.vyx
    return OperatorOperand(ty.vyx, carrier, SCALARS[carrier], ty.native,
                           formal if carrier == ty.vyx else f"{formal} as i32",
                           f"static_cast<{ty.native}>({native_arg})")


def ordering_result(symbol):
    returned = symbol["return"]
    if symbol.get("member_name") == "operator<=>" and returned and returned["type"].get("reference") == "value":
        name = record_name(returned)
        if name in ORDERING_TYPES:
            return name
    return ""


def operator_method(s, native_class, classes, resources, layouts, methods, fallback_methods, bridge):
    spelling = s["member_name"]
    token = spelling[len("operator"):].strip()
    owner = s.get("owner")
    static = bool(s.get("is_static"))
    params = s["params"] if owner else s["params"][1:]
    method = method_name(token, len(params))
    if s["control_flow"].get("unwind") != "no_unwind" or s["abi"].get("variadic"):
        raise ValueError("operator requires a fixed noexcept signature")
    if owner:
        qualifier = "const" if s.get("is_const") else ""
        qualifiers = " ".join(s.get("cpp_receiver_qualifiers", qualifier).split())
        if qualifiers not in (qualifier, (qualifier + " &").strip()):
            raise ValueError("operator requires a non-volatile lvalue receiver")
        mutable = not static and not s.get("is_const")
    else:
        receiver = operator_operand(s["params"][0], classes, "self", "p")
        mutable = receiver.formal.startswith("&mut ")
    postfix = token in UPDATES and len(params) == 1
    if postfix and (params[0]["type"].get("cpp_type") != "int" or params[0]["type"].get("reference") != "value"):
        raise ValueError("postfix operator requires a native int marker")
    operands = [] if postfix else [operator_operand(v, classes, f"a{i}", f"a{i}") for i, v in enumerate(params)]
    returned = s["return"]
    ordering = ordering_result(s)
    result = OperatorType("CppOrdering", ordering) if ordering else operator_type(returned, classes)
    pointer = returned is not None and returned["type"].get("reference") == "pointer"
    conversion = method is None
    if method is None:
        if owner and not params and re.match(r"[A-Za-z_]", token) and token not in {"new", "delete", "co_await"}:
            method = "to_" + ("rawptr" if pointer else result.vyx)
        else:
            raise ValueError("no corresponding Vyx operator for this arity")
    ref = operator_reference(returned["type"]) if returned and not pointer else ""
    native_result = result.native
    if pointer:
        native_result = ("const " if returned["type"].get("pointee_const") else "") + native_result + "*"
        if returned["ownership"] != "borrow":
            raise ValueError("an operator pointer result requires borrowed ownership")
    elif ref:
        native_result = ("const " if ref != "mutable" else "") + native_result + "&"
    if conversion:
        spelling = "operator " + native_result
    # The ordinary C++ prefix overload often returns an opaque receiver by
    # reference. The Vyx wrapper exposes the mutation without exporting that
    # native address as a reference to the wrapper itself.
    statement = token in ASSIGNMENTS or (token in UPDATES and not postfix and ref and result.record)
    if token in ASSIGNMENTS and not mutable:
        raise ValueError("assignment operator requires &mut self")
    if token in COMPARISONS and (result.vyx != "bool" or ref or pointer):
        raise ValueError("comparison operator requires a bool result")
    borrow = ref and not statement
    if borrow:
        if not owner or result.record or returned["ownership"] != "borrow" or returned.get("borrow_from") != "receiver":
            raise ValueError("borrowed operator result requires a scalar lvalue with borrow_from=receiver")
        if ref == "mutable":
            if not mutable:
                raise ValueError("mutable operator result requires an exclusive receiver")
            if method in {"index", "index_at", "deref"}:
                method += "_mut"
    elif method == "deref":
        raise ValueError("dereference operator requires a borrowed result")
    if not statement and result.record and not pointer and (result.native in resources or returned["ownership"] not in {"copy", "move", "owned"}):
        raise ValueError("by-value operator result requires an owning return with an ordinary destructor")
    signature = (method, tuple(p.formal for p in operands), not mutable)
    previous = methods.get(signature)
    if previous is not None:
        prior_owner = previous.get("owner")
        if (owner and prior_owner and owner in public_ancestors(prior_owner, layouts)[1:]
                and previous["member_name"] == spelling
                and [p["type"] for p in previous["params"]] == [p["type"] for p in params]):
            return None
        raise AmbiguousOperator(f"ambiguous Vyx operator method {classes[native_class]}.{method}{signature[1]}")
    methods[signature] = s
    actuals = ["0"] if postfix else [p.into_native for p in operands]
    setup = ""
    if static:
        native_params = ", ".join(p.native_type for p in operands)
        setup = (f"using Method = {native_result} (*)({native_params}) noexcept; "
                 f"auto method = static_cast<Method>(&{owner}::{spelling}); ")
        invoke = f"method({', '.join(actuals)})"
    elif owner:
        suffix = (" " + qualifiers) if qualifiers else ""
        native_params = "int" if postfix else ", ".join(p.native_type for p in operands)
        cv = "const " if qualifier else ""
        setup = (f"using Method = {native_result} ({owner}::*)({native_params}){suffix} noexcept; "
                 f"auto method = static_cast<Method>(&{owner}::{spelling}); "
                 f"auto* receiver = static_cast<{cv}{owner}*>(static_cast<{cv}{native_class}*>(p)); ")
        invoke = f"(receiver->*method)({', '.join(actuals)})"
    else:
        namespace, separator, _ = s["name"].rpartition("::")
        if separator:
            class_name(namespace)
            setup = f"using namespace ::{namespace}; "
        invoke = f"{spelling}(" + ", ".join([receiver.into_native, *actuals]) + ")"
    checks = f"static_assert(noexcept({invoke})); static_assert(std::is_same_v<decltype({invoke}), {native_result}>); "
    return_type = "void" if statement else ("rawptr" if pointer else result.vyx)
    carrier = "rawptr" if borrow or (return_type != "void" and result.record) else return_type
    if carrier in SMALL_SCALARS or ordering:
        carrier = "i32"
    if statement:
        body = f"static_cast<void>({invoke});"
    elif borrow:
        body = f"return const_cast<void*>(static_cast<const void*>(&({invoke})));"
    elif pointer:
        body = f"return const_cast<void*>(static_cast<const void*>({invoke}));"
    elif ordering:
        body = f"auto order = {invoke}; return order < 0 ? -1 : order > 0 ? 1 : order == 0 ? 0 : 2;"
    elif result.record:
        body = f"return new {result.native}({invoke});"
    else:
        body = f"return {invoke};"
    bridge_args = [("p", "rawptr", "void*")]
    bridge_args += [(f"a{i}", p.bridge_type, p.c_type) for i, p in enumerate(operands)]
    entry = bridge(bridge_args, carrier, setup + checks + body)
    params = ["&mut self" if mutable else "&self"] + [f"a{i}: {p.formal}" for i, p in enumerate(operands)]
    arguments = ", ".join(["self.handle", *(p.into_bridge for p in operands)])
    call = f"{entry}({arguments})"
    formals = "(" + ", ".join(params) + ")"
    if return_type == "void":
        body = call + ";"
    elif pointer:
        body = f"return {call};"
    elif ordering:
        body = (f"let order = {call}; "
                "return match order { case -1 => CppOrdering::Less, case 0 => CppOrdering::Equal, "
                "case 1 => CppOrdering::Greater, default => CppOrdering::Unordered, };")
    elif borrow:
        constructor = "ptr_borrow_mut" if ref == "mutable" else "ptr_borrow"
        body = f"return {constructor}({call} as *{return_type}, self);"
        return_type = ("&mut " if ref == "mutable" else "&") + return_type
    elif result.record:
        body = f"return {return_type} {{ handle: {call}, live: true }};"
    elif return_type == "bool":
        body = f"return {call} != 0;"
    elif carrier != return_type:
        body = f"return {call} as {return_type};"
    else:
        body = f"return {call};"
    definition = formals + f" -> {return_type} {{ {body} }}"
    if method in {"index_mut", "index_at_mut", "deref_mut"}:
        reader = method.removesuffix("_mut")
        fallback_methods.append(((reader, signature[1]), f"pub fn {reader}{definition}"))
    if token == "<=>" and (ordering or (result.vyx in SCALARS and not ref and not pointer)):
        if ordering:
            comparisons = {"lt": "order == -1", "le": "order <= 0", "gt": "order == 1",
                           "ge": "order == 0 || order == 1"}
        else:
            comparisons = {"lt": "order < 0", "le": "order <= 0", "gt": "order > 0", "ge": "order >= 0"}
        for name, comparison in comparisons.items():
            decl = f"pub fn {name}{formals} -> bool {{ let order = {call}; return {comparison}; }}"
            fallback_methods.append(((name, signature[1]), decl))
    return f"pub fn {method}{definition}"


class AmbiguousOperator(ValueError):
    pass


def generate(doc, module, classes, overrides, virtuals, resources, header, prefix):
    layouts = {row["type_name"]: row for row in doc["exports"]["layouts"]}
    symbols = doc["exports"]["symbols"]
    cpp = ['#include <cstdint>', '#include <cstdlib>', '#include <new>',
           '#include <type_traits>', '#include ' + json.dumps(header.as_posix())]
    if virtuals:
        cpp += ["#include <atomic>",
                   f"""struct {prefix}_lock {{
    std::atomic_flag& active;
    explicit {prefix}_lock(std::atomic_flag& flag) noexcept : active(flag) {{
        if (active.test_and_set(std::memory_order_acquire)) std::abort();
    }}
    ~{prefix}_lock() {{ active.clear(std::memory_order_release); }}
}};"""]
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

    aliases = {native: class_name(native) for native in classes}
    if len(set(aliases.values())) != len(classes):
        raise ValueError("selected classes must have distinct Vyx names")
    if any(ordering_result(s) and (s.get("owner") in aliases or (
            not s.get("owner") and s["params"] and record_name(s["params"][0]) in aliases)) for s in symbols):
        if "CppOrdering" in aliases.values():
            raise ValueError("CppOrdering is reserved by the C++ comparison binding")
        api.append("pub enum CppOrdering { Less, Equal, Greater, Unordered }")
    used = set()
    for native, name in aliases.items():
        layout = layouts.get(native)
        if not layout or name in VYX_RESERVED:
            raise ValueError(f"missing representable class {native}")
        life = layout["lifecycle"]
        destroy = life.get("destroy", {})
        if not (destroy.get("available") and destroy.get("accessible")
                and (destroy.get("trivial") or destroy.get("unwind") == "no_unwind")):
            raise ValueError(f"{native} needs an accessible noexcept destructor")
        cpp.append(f'static_assert(sizeof({native}) == {layout["size"]} && alignof({native}) == {layout["alignment"]});')
        cpp.append(f'static_assert(std::is_nothrow_destructible_v<{native}>);')
        release = resources.get(native)
        destroy_body = f"delete static_cast<{native}*>(p);"
        if release:
            candidates = [s for s in symbols if s["name"] == release and s["kind"] == "function"
                          and s["visibility"] == "public" and not s.get("owner") and s["return"] is None
                          and len(s["params"]) == 1 and s["params"][0]["ownership"] == "move"
                          and record_name(s["params"][0]) == native
                          and s["params"][0]["type"]["reference"] == "pointer"
                          and s["control_flow"]["unwind"] == "no_unwind" and not s["abi"].get("variadic")]
            if len(candidates) != 1:
                raise ValueError(f"{release} must be a measured noexcept consuming release of {native}")
            op = life.get("operations", {}).get("release", {}).get("symbol")
            if op and op not in (release, candidates[0]["link_name"]):
                raise ValueError("resource releaser conflicts with lifecycle contract")
            destroy_body = f"static_assert(noexcept({release}(static_cast<{native}*>(p)))); {release}(static_cast<{native}*>(p));"
        delete = bridge([("p", "rawptr", "void*")], "void", destroy_body)
        api += [f"pub struct {name} {{ handle: rawptr, live: bool }}", f"impl {name} {{",
                f"fn drop(&mut self) -> void {{ if (self.live) {{ {delete}(self.handle); }} }}"]
        ancestors = public_ancestors(native, layouts)
        for owner in ancestors:
            class_name(owner)
        methods = {}
        constructors, callbacks, typed_callbacks = [], [], []
        context = f"{prefix}_{name}_context"
        native_callbacks = []
        for owner in ancestors:
            for s in symbols:
                if s.get("owner") != owner or s["visibility"] != "public":
                    continue
                if s["kind"] == "constructor" and owner == native and not release:
                    constructors.append(s)
                if s["kind"] != "method" or s.get("is_static"):
                    continue
                if operator_name(s["member_name"]):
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
                methods[signature] = s
                ret, cret, native_ret = scalar(s["return"])
                args = [(f"a{i}", t, ct) for i, (t, ct, _) in enumerate(types)]
                actuals = ", ".join(f"static_cast<{t[2]}>(a{i})" for i, t in enumerate(types))
                receiver = "const " if s.get("is_const") else ""
                invoke = f"static_cast<{receiver}{owner}*>(static_cast<{native}*>(p))->{method}({actuals})"
                sym = bridge([("p", "rawptr", "void*")] + args, ret,
                             f"static_assert(noexcept({invoke})); return {invoke};")
                params = ["&self" if receiver else "&mut self"] + [f"{a}: {t}" for a,t,_ in args]
                call = f"{sym}(" + ", ".join(["self.handle"] + [a for a,_,_ in args]) + ")"
                api.append(f"pub fn {method}(" + ", ".join(params) + f") -> {ret} {{ " +
                           ("" if ret == "void" else "return ") + call + "; }")
                key = f"{native}.{method}"
                if key in overrides or key in virtuals:
                    if key in used or not s.get("is_virtual") or s.get("is_final") or layout["traits"].get("final"):
                        raise ValueError(f"ambiguous or non-overridable {key}")
                    used.add(key)
                    signature = (f"{native_ret} {method}(" + ", ".join(f"{t[2]} a{i}" for i, t in enumerate(types)) +
                                 f") {receiver}noexcept override")
                    values = [a for a,_,_ in args]
                    if key in overrides:
                        callback = overrides[key]
                        cpp.append(f'extern "C" {cret} {callback}(' + ", ".join(t[1] for t in types) + ") noexcept;")
                        callbacks.append(f"{signature} {{ return {callback}({', '.join(values)}); }}")
                    else:
                        member = CallbackMethod(method, tuple(t[0] for t in types), ret, not receiver)
                        typed_callbacks.append(member)
                        callback_type = f"{context}_{member.field}"
                        native_params = ", ".join(["void*", *(t[1] for t in types)])
                        cpp.append(f'extern "C" {{ using {callback_type} = {cret}(*)({native_params}); }}')
                        native_callbacks.append(f"{signature} {{ {prefix}_lock lock(active); "
                                                f"return callbacks.{member.field}({', '.join(['callbacks.state', *values])}); }}")
        operator_symbols = [
            s for owner in ancestors for s in symbols
            if s.get("owner") == owner and s["kind"] == "method"
            and s["visibility"] == "public" and operator_name(s["member_name"])
            and (not s.get("is_static") or s["member_name"] in {"operator[]", "operator()"})
        ]
        operator_symbols += [
            s for s in symbols if s["kind"] == "function" and not s.get("owner")
            and s["visibility"] == "public" and operator_name(s["member_name"]) and s["params"]
            and record_name(s["params"][0]) == native
        ]
        fallback_methods = []
        for s in operator_symbols:
            try:
                declaration = operator_method(s, native, aliases, resources, layouts, methods, fallback_methods, bridge)
                if declaration is not None:
                    api.append(declaration)
            except AmbiguousOperator:
                raise
            except ValueError as exc:
                print(f"DCI class-stub: {s['name']}: {exc}", file=sys.stderr)
        explicit = {signature[:2] for signature in methods}
        api.extend(declaration for signature, declaration in fallback_methods if signature not in explicit)
        api.append("}")
        subclass = f"{prefix}_{name}"
        if callbacks or typed_callbacks:
            cpp.append(f"static_assert(std::has_virtual_destructor_v<{native}>);")
        if callbacks:
            cpp.append(f"struct {subclass} final : {native} {{ using {native}::{name}; " +
                       " ".join(callbacks) + " };")
        typed_subclass = f"{subclass}_typed"
        typed_factories = 0
        default = life.get("default_construct", {})
        if (not release and not layout["traits"].get("abstract") and not any(not s["params"] for s in constructors)
                and default.get("available") and default.get("accessible") and default.get("trivial")):
            create = bridge([], "rawptr",
                            f"static_assert(std::is_nothrow_default_constructible_v<{native}>); return new {native}();")
            api.append(f"pub fn new_{name}() -> {name} {{ return {name} {{ handle: {create}(), live: true }}; }}")
        if typed_callbacks:
            trait = name + "Overrides"
            api.extend(callback_trait(trait, typed_callbacks, context))
            release_type = f"{context}_release"
            cpp.append(f'extern "C" {{ using {release_type} = void(*)(void*); }}')
            callback_fields = " ".join(f"{context}_{m.field} {m.field};" for m in typed_callbacks)
            cpp += [f"struct {context} {{ void* state; {release_type} release; {callback_fields} }};",
                    f"""struct {typed_subclass} final : {native} {{
    using {native}::{name};
    {context} callbacks{{}};
    mutable std::atomic_flag active = ATOMIC_FLAG_INIT;
    ~{typed_subclass}() noexcept override {{ if (callbacks.release) callbacks.release(callbacks.state); }}
    {" ".join(native_callbacks)}
}};"""]
            api.append(f"fn {context}_drop<T>(state: rawptr) -> void {{ delete(state as *T); }}")
        for s in constructors:
            if s["control_flow"].get("unwind") != "no_unwind" or s["abi"].get("variadic"):
                continue
            types = [scalar(v) for v in s["params"]]
            args = [(f"a{i}", t, ct) for i, (t,ct,_) in enumerate(types)]
            actuals = ", ".join(f"static_cast<{t[2]}>(a{i})" for i,t in enumerate(types))
            targets = [] if layout["traits"].get("abstract") else [(native, "new_")]
            if callbacks:
                targets.append((subclass, "override_"))
            for target, factory in targets:
                sym = bridge(args, "rawptr", f"static_assert(noexcept({target}({actuals}))); " +
                             f"return static_cast<{native}*>(new {target}({actuals}));")
                api.append(f"pub fn {factory}{name}(" + ", ".join(f"{a}: {t}" for a,t,_ in args) +
                           f") -> {name} {{ return {name} {{ handle: {sym}(" + ", ".join(a for a,_,_ in args) + "), live: true }; }")
            if typed_callbacks:
                typed_factories += 1
                context_args = [("state", "rawptr", "void*"), ("release", "cfn(rawptr) -> void", release_type)]
                context_args += [(m.field, m.callback_type, f"{context}_{m.field}") for m in typed_callbacks]
                callbacks_init = ", ".join(arg for arg, _, _ in context_args)
                sym = bridge(context_args + args, "rawptr",
                             f"static_assert(noexcept({typed_subclass}({actuals}))); "
                             f"auto* p = new (std::nothrow) {typed_subclass}({actuals}); "
                             f"if (p) p->callbacks = {{{callbacks_init}}}; "
                             f"return static_cast<{native}*>(p);")
                # The concrete helper is published as a Vyx declaration so
                # a separate client can instantiate the generic owner factory.
                helper = f"{sym}_create"
                parameters = ", ".join(f"{arg}: {ty}" for arg, ty, _ in context_args + args)
                native_args = ", ".join(arg for arg, _, _ in context_args + args)
                api.append(f"fn {helper}({parameters}) -> rawptr {{ return {sym}({native_args}); }}")
                formal = ", ".join(["state: T", *(f"{arg}: {ty}" for arg, ty, _ in args)])
                callbacks_value = ", ".join(["address as rawptr", f"{context}_drop::<T>",
                                            *(m.entry(context) for m in typed_callbacks), *(a for a, _, _ in args)])
                api.append(f"""pub fn override_{name}_with<T>({formal}) -> Option<{name}> where T: {trait} {{
    let address = new(state);
    let handle = {helper}({callbacks_value});
    if (ptr_is_null(handle)) {{ delete(address); return None; }}
    return Some({name} {{ handle: handle, live: true }});
}}""")
        if typed_callbacks and not typed_factories:
            raise ValueError(f"{name} needs an accessible noexcept constructor for typed overrides")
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
                factory = (result and record_name(result) == native and result["type"].get("reference") == "pointer"
                           and result["ownership"] in ("move", "owned") and not result["type"].get("pointee_const"))
                inputs = [p for p in s["params"] if record_name(p) == native and p["type"].get("reference") == "pointer"
                          and p["ownership"] == "move"]
                if not (factory or inputs):
                    continue
                spelling = identifier(s["name"])
                args, formal, actual, call_args, setup = [], [], [], [], []
                for i, param in enumerate(s["params"]):
                    arg = f"a{i}"
                    if param in inputs:
                        args.append((arg, "rawptr", "void*")); formal.append(f"{arg}: {name}")
                        actual.append(f"static_cast<{native}*>({arg})")
                        setup.append(f"var moved{i} = {arg}; moved{i}.live = false;")
                        call_args.append(f"moved{i}.handle")
                    else:
                        typ, ct, native_type = scalar(param)
                        args.append((arg,typ,ct)); formal.append(f"{arg}: {typ}")
                        actual.append(f"static_cast<{native_type}>({arg})"); call_args.append(arg)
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
    selected = set(overrides) | virtuals
    if selected != used:
        raise ValueError(f"unresolved overrides: {sorted(selected-used)}")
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
    virtuals = set(args.virtuals)
    if len(virtuals) != len(args.virtuals) or virtuals & overrides.keys():
        raise ValueError("expected unique, disjoint --virtual and --override methods")
    resources = {}
    for pair in args.resource:
        key, sep, release = pair.partition("=")
        if not sep or key not in args.classes or key in resources:
            raise ValueError("expected unique selected Class=release")
        resources[key] = identifier(release)
    config = json.dumps([args.module, args.classes, sorted(overrides.items()), sorted(virtuals), sorted(resources.items())]).encode()
    prefix = "vyxdci_" + hashlib.sha256(blob + config).hexdigest()[:24]
    cpp, vyx = generate(doc, args.module, args.classes, overrides, virtuals, resources, header, prefix)
    standard = doc["source"].get("cxx_standard", "c++17")
    if not re.fullmatch(r"(?:c|gnu)\+\+(?:17|20|23|26|2a|2b|2c)", standard):
        standard = "c++17"
    directory = Path(args.output_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    stem = args.module
    # Embed the producer bridge's identity in the object filename so an
    # interrupted regeneration cannot silently relink an older module.
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        tmp = Path(tmp)
        source, obj = tmp/"bridge.cpp", tmp/"bridge.o"
        source.write_text(cpp, encoding="utf8")
        subprocess.run([args.compiler, f"-std={standard}", "-c", source, "-o", obj], check=True)
        interface = tmp/"module.vyx"
        interface.write_text(vyx, encoding="utf8")
        obj.replace(directory/(prefix+".o"))
        interface.replace(directory/(stem+".vyx"))
    print(directory/(prefix+".o"))
    return 0

