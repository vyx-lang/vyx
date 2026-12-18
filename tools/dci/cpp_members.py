"""Native C++ member expressions for the Clang adapter.

Clang resolves member lookup, overloads, default arguments, virtual calls,
constructor cleanup and exception regions against the supplied public headers.
The probes exist only on stdin. Only available_externally LLVM definitions
are passed to the consumer. They cannot supply linkable entry points.
"""
import binascii
import hashlib
import json
from pathlib import Path
import re
import subprocess
try:
    import tomllib
except ImportError:
    import tomli as tomllib

try:
    from . import cpp_placement, dcib
    from .dci_validate import member_parameter_plan
except ImportError:
    import cpp_placement, dcib
    from dci_validate import member_parameter_plan

SCALAR = {"i32": "int", "u32": "unsigned int", "u64": "unsigned long long",
          "i64": "long long", "f32": "float", "f64": "double",
          "rawptr": "void*", "*u8": "unsigned char*", "void": "void"}
ID = r"[A-Za-z_]\w*"


# A class has one opaque owner type across all members of its contract.
# Only classes needing deferred construction use the larger owner. An
# ordinary return or out_init must also work for the same immovable T.
OWNER_STORAGE = r"""
#include <optional>
#include <new>
#include <type_traits>
namespace dci_native_members_v2 {
template<class T, bool Deferred> struct dci_owner {
    using storage = T;
    static T& get(storage* p) noexcept { return *p; }
    static T& output(storage* p) noexcept { return *p; }
    static bool ready(storage*) noexcept { return true; }
    static auto prepare() { return std::make_unique<T>(); }
    template<class F> static auto make(F init) {
        return std::unique_ptr<T>(new T(init()));
    }
};
template<class T> struct dci_owner<T, true> {
    // Raw storage has no active member until placement new completes.
    // Keep the lifetime flag outside the bytes the producer may overwrite.
    struct raw {};
    struct storage {
        union { std::optional<T> pending; T direct; };
        const bool deferred;
        bool live;
        storage() : pending(), deferred(true), live(false) {}
        explicit storage(raw) noexcept : deferred(false), live(false) {}
        template<class F> explicit storage(F init) : direct(init()), deferred(false), live(true) {}
        storage(const storage&) = delete;
        T* address() noexcept { return std::addressof(direct); }
        ~storage() {
            if (deferred) std::destroy_at(std::addressof(pending));
            else if (live) std::destroy_at(std::launder(address()));
        }
    };
    static T& get(storage* p) noexcept { return p->deferred ? *p->pending : *std::launder(p->address()); }
    static auto place() { return std::make_unique<storage>(raw{}); }
    static auto prepare() {
        if constexpr (std::is_default_constructible_v<T>) return make([] { return T(); });
        else return std::make_unique<storage>();
    }
    static auto& output(storage* p) noexcept {
        if constexpr (std::is_default_constructible_v<T>) return get(p);
        else return p->pending;
    }
    static bool ready(storage* p) noexcept { return p->deferred ? p->pending.has_value() : p->live; }
    template<class F> static auto make(F init) { return std::make_unique<storage>(init); }
};
}
"""


def member_selector(signature, selection):
    if isinstance(selection, str):
        return selection, {}, {}
    if not isinstance(selection, dict) or selection.keys() - {"expr", "out_init", "out_place"}:
        raise ValueError(f"expected a member expression or an expr/out_init/out_place table: {signature}")
    initializers = selection.get("out_init", {})
    if not isinstance(initializers, dict):
        raise ValueError(f"expected a table of out_init expressions: {signature}")
    for name, expr in initializers.items():
        if not isinstance(expr, str) or not expr.strip() or any(c in expr for c in ";\n\r"):
            raise ValueError(f"expected one out_init expression for {name}: {signature}")
    placement = selection.get("out_place", {})
    if isinstance(placement, list):
        if (not placement or not all(isinstance(k, str) for k in placement)
                or len(set(placement)) != len(placement)):
            raise ValueError(f"expected distinct out_place names: {signature}")
        placement = dict.fromkeys(placement, "track")
    if (not isinstance(placement, dict) or ("out_place" in selection and not placement)
            or any(v not in ("track", "flag", "success") for v in placement.values())):
        raise ValueError(f"expected out_place names or a table of track, flag or success: {signature}")
    if placement.keys() & initializers.keys():
        raise ValueError(f"out_place and out_init cannot target the same output: {signature}")
    return selection.get("expr", ""), initializers.copy(), placement.copy()


def argument(text, types):
    name, _, spelling = text.partition(":")
    name, spelling = name.strip(), spelling.strip()
    if name == "self" or name.startswith("dci_"):
        raise ValueError(f"reserved parameter {name}")
    match = re.fullmatch(r"(?:(move|share|out|&mut)\s+|(&)\s*)?(\*?\w+)", spelling)
    if not match:
        raise ValueError(f"invalid parameter {text}")
    mode, ref, ty = match.groups()
    if ty == "void" or ty not in types and ty not in SCALAR:
        raise ValueError(f"invalid parameter {text}")
    if ty in types:
        if mode == "share" and not types[ty]["shared"]:
            raise ValueError(f"share requires a shared owner: {text}")
        return name, ty, "borrow_mut" if mode == "&mut" else mode or "borrow"
    if ref or mode not in (None, "out"):
        raise ValueError(f"scalar parameters require copy or out: {text}")
    return name, ty, mode or "copy"


def run(argv, data):
    child = subprocess.run(argv, input=data, stdout=subprocess.PIPE)
    if child.returncode:
        raise ValueError("Clang rejected the native member selection")
    return child.stdout


def read_api(paths):
    types, methods = {}, {}
    for path in paths:
        api = tomllib.loads(Path(path).read_text(encoding="utf8"))
        if api.keys() - {"shared", "values", "members"}:
            raise ValueError(f"{path}: unknown member selection section")
        for group in ("shared", "values"):
            for name, cpp in api.get(group, {}).items():
                if (not re.fullmatch(ID, name) or name in types or name in SCALAR
                        or not isinstance(cpp, str) or not cpp.strip()):
                    raise ValueError(f"invalid or duplicate native class {name}")
                shared = group == "shared"
                storage = f"std::shared_ptr<{cpp}>" if shared else cpp
                types[name] = dict(name=name, native=storage, object=cpp, shared=shared, members=[])
        for signature, selector in api.get("members", {}).items():
            if signature in methods:
                raise ValueError(f"duplicate native member {signature}")
            methods[signature] = selector
    if not types or not methods:
        raise ValueError("empty native class selection")
    return types, methods


def emit(types, methods, namespace, tracker):
    headers = ["#include <memory>", "#include <utility>", "#include <span>", "#include <vector>",
               "#include <string>", "#include <stdexcept>", "#include <cstdint>", OWNER_STORAGE]
    lines = []
    deferred_candidates = set()
    placed_types = set()
    for name, cls in types.items():
        headers += [f"using Dci_{name} = {cls['native']};",
                    f'extern const unsigned long long dci_size_{name} asm("dci_size_{name}") = sizeof(Dci_{name});',
                    f'extern const unsigned long long dci_align_{name} asm("dci_align_{name}") = alignof(Dci_{name});']
    selected = len(methods)
    operations = dict(methods)
    for name, cls in types.items():
        operations[f"{name}!drop()"] = ""
        if cls["shared"]:
            operations[f"{name}.clone() -> {name}"] = "self"
    for ordinal, (signature, selection) in enumerate(operations.items()):
        expr, initializers, placement = member_selector(signature, selection)
        match = re.fullmatch(rf"({ID})(::|[.!])({ID})\(([^)]*)\)(?:\s*->\s*(\S+))?", signature)
        if not match:
            raise ValueError(f"invalid member selection: {signature}")
        owner, mode, method, arguments, result = match.groups()
        result = result or "void"
        if (owner not in types or result not in types and result not in SCALAR
                or not isinstance(expr, str) or ordinal < selected and method in {"drop", "clone"}):
            raise ValueError(f"invalid native member or reserved lifecycle name: {signature}")
        cls = types[owner]
        receiver = {"::": "static", ".": "borrow", "!": "borrow_mut"}[mode]
        drop = method == "drop"
        params, formals, setup, names = [], [], [], []
        guards, outputs, prepare, checks, publish = [], [], [], [], []
        tracked, completed = [], []

        def param(name, ty, own):
            if not re.fullmatch(ID, name) or any(p["name"] == name for p in params):
                raise ValueError(f"invalid parameter {name}")
            params.append(dict(name=name, type=ty, ownership=own))
            if own == "out":
                outputs.append((name, ty))
                if ty in types:
                    init = initializers.pop(name, None)
                    policy = placement.pop(name, None)
                    if policy:
                        if types[ty]["shared"]:
                            raise ValueError(f"out_place requires a [values] class: {name}")
                        placed_types.add(ty)
                        prepare.append(f"auto dci_out_{name} = DciOwner_{ty}::place();")
                        prepare.append(f"auto* const {name} = dci_out_{name}->address();")
                        if policy == "track":
                            tracked.append(name)
                        elif policy == "flag":
                            if not re.search(rf"\bdci_live_{name}\b", expr):
                                raise ValueError(f"out_place flag requires dci_live_{name} in expr")
                            prepare.append(f"bool& dci_live_{name} = dci_out_{name}->live;")
                        else:
                            completed.append(f"dci_out_{name}->live = true;")
                        checks.append(f"if (!dci_out_{name}->live) return -5;")
                    elif init is None:
                        deferred_candidates.add(ty)
                        prepare.append(f"auto dci_out_{name} = DciOwner_{ty}::prepare();")
                        prepare.append(f"auto& {name} = DciOwner_{ty}::output(dci_out_{name}.get());")
                        checks.append(f"if (!DciOwner_{ty}::ready(dci_out_{name}.get())) return -5;")
                    else:
                        prepare.append(f"auto dci_out_{name} = DciOwner_{ty}::make([&] {{ return Dci_{ty}(({init})); }});")
                        prepare.append(f"auto& {name} = DciOwner_{ty}::get(dci_out_{name}.get());")
                    if types[ty]["shared"]:
                        checks.append(f"if (!{name}) return -4;")
                    publish.append(f"dci_slot_{name} = dci_out_{name}.release();")
                else:
                    prepare.append(f"{SCALAR[ty]} {name}{{}};")
                    publish.append(f"dci_slot_{name} = {name};")
            elif ty in types:
                formals.append(f"DciOwner_{ty}::storage* const& dci_slot_{name}")
                if own == "move":
                    # Take every consumed slot before a constructor or call can throw.
                    guards.append(f"std::unique_ptr<DciOwner_{ty}::storage> dci_take_{name}(dci_slot_{name});")
                    setup.append(f"auto& {name} = DciOwner_{ty}::get(dci_take_{name}.get());")
                elif own == "share":
                    setup.append(f"Dci_{ty} {name} = DciOwner_{ty}::get(dci_slot_{name});")
                else:
                    qual = "const " if own == "borrow" else ""
                    setup.append(f"{qual}Dci_{ty}& {name} = DciOwner_{ty}::get(dci_slot_{name});")
            else:
                formals.append(f"{SCALAR[ty]} {name}")
        if mode != "::":
            param("self", owner, receiver)
        for arg in filter(None, map(str.strip, arguments.split(","))):
            name, ty, flow = argument(arg, types)
            param(name, ty, flow)
            names.append(f"std::move({name})" if flow in ("move", "share") else name)
        if initializers:
            raise ValueError(f"out_init requires a class output parameter: {', '.join(initializers)}")
        if placement:
            raise ValueError(f"out_place requires a class output parameter: {', '.join(placement)}")
        if tracked:
            if expr:
                raise ValueError("tracked out_place requires a direct member call")
            prepare.extend(tracker.observe(cls["object"], method, tracked))
            publish.append("dci_observer.publish();")
        if not expr:
            if mode == "::":
                prefix = cls["object"] + "::"
            else:
                prefix = "self->" if cls["shared"] else "self."
            expr = f'{prefix}{method}({", ".join(names)})'
        if any(c in expr for c in ";\n\r"):
            raise ValueError(f"expected one member expression: {signature}")
        plan = member_parameter_plan(params)
        intrinsic = f"__dci_expr_{plan}{namespace}_{len(cls['members'])}_{owner}"
        if result in types:
            formals.append(f"DciOwner_{result}::storage*& dci_result")
        elif result != "void":
            formals.append(f"{SCALAR[result]}& dci_result")
        for name, ty in outputs:
            carrier = f"DciOwner_{ty}::storage*" if ty in types else SCALAR[ty]
            formals.append(f"{carrier}& dci_slot_{name}")
        ret = dict(type=result, ownership="owned" if result in types else "copy")
        member = dict(name=method, receiver=receiver, params=params, kind="destructor" if drop else "member",
                      access="public", intrinsic=intrinsic, **{"return": ret},
                      boundary="no_unwind" if drop else "translate")
        cls["members"].append(member)
        prototype = ('[[gnu::used,gnu::always_inline]] inline ' + ("void" if drop else "int")
                     + f' {owner}_{method}_{namespace}_{ordinal}({", ".join(formals)}) noexcept')
        lines += [f'{prototype} asm("{intrinsic}");', prototype + " {"]
        if drop:
            cls["lifecycle"] = dict(storage="stable", destruction="operation", copy="forbidden",
                                    move="transfer", destroy=intrinsic)
            lines += [f"static_assert(std::is_nothrow_destructible_v<Dci_{owner}>);", "delete dci_slot_self;", "}"]
            continue
        lines += [*guards, "try {", *setup, *prepare]
        if result in types:
            lines.append(f"auto dci_return = DciOwner_{result}::make([&] {{ return Dci_{result}({expr}); }});")
            if types[result]["shared"]:
                checks.append("if (!*dci_return) return -4;")
            publish.insert(0, "dci_result = dci_return.release();")
        elif result == "void":
            lines += [f"{expr};"]
        else:
            lines.append(f"auto dci_return = static_cast<{SCALAR[result]}>({expr});")
            publish.insert(0, "dci_result = dci_return;")
        # All results already occupy their final allocations. Only transfer
        # the owner pointers once the whole payload has been validated.
        lines += [*completed, *checks, *publish, "return 0;", "} catch (...) { return -3; }", "}"]
    if tracker.methods:
        headers.append(tracker.declaration())
    for name in types:
        deferred = f"!std::is_default_constructible_v<Dci_{name}>" if name in deferred_candidates else "false"
        if name in placed_types:
            deferred = "true"
        headers.append(f"using DciOwner_{name} = dci_native_members_v2::dci_owner<Dci_{name}, {deferred}>;")
    return "\n".join(headers + lines)


def extract(request):
    compiler = request.extractor or request.compiler or "clang++"
    triple = request.target
    windows = "windows-msvc" in triple
    arch = triple.split("-", 1)[0]
    if not ((arch == "x86_64" and (windows or "linux" in triple))
            or (arch == "aarch64" and "linux-android" in triple)):
        raise ValueError(f"unsupported native member target: {triple}")
    types, methods = read_api(request.many("member_api"))
    features = {}
    for flag in request.many("member_feature"):
        name, _, state = flag.partition("=")
        if not re.fullmatch(ID, name) or name in features or state not in ("on", "off"):
            raise ValueError(f"invalid or duplicate member feature {flag}, expected NAME=on or NAME=off")
        features[name] = state == "on"
    files = [Path(f).resolve().as_posix() for f in request.sources]
    if not files or any('"' in f or "\n" in f for f in files):
        raise ValueError("expected original public headers")
    includes = "\n".join(f'#include "{f}"' for f in files)
    # An older probe for the same manifest deletes a bare T*. Keep its
    # intrinsics distinct when old and new bitcode are linked together.
    sources = request.many("placement_source")
    identity = ("inplace-out-v2", types, methods, triple)
    if sources:
        identity += ("address-tracking-v1", tuple(Path(path).name for path in sources))
    namespace = hashlib.sha256(repr(identity).encode()).hexdigest()[:16]
    tracker = cpp_placement.Placement(namespace, sources)
    source = includes + "\n" + emit(types, methods, namespace, tracker)
    if bool(sources) != bool(tracker.methods):
        raise ValueError("tracked out_place and --placement-source must be used together")
    args = [compiler, "--target=" + triple, "-std=" + request.get("std"), "-x", "c++",
            "-O1", "-fPIC" if not windows else "-fms-runtime-lib=dll", "-fexceptions", "-fcxx-exceptions"]
    for directory in request.many("include_dir"):
        args += ["-I", str(directory)]
    args.extend([*request.compiler_args, *request.extractor_args, *request.passthrough])
    ir = run([*args, "-S", "-emit-llvm", "-o", "-", "-"], source.encode()).decode()
    for name, cls in types.items():
        for field, key in (("size", "size"), ("align", "alignment")):
            fact = re.search(rf"^@dci_{field}_{name} = .*constant i64 (\d+)", ir, re.M)
            if not fact:
                raise ValueError(f"missing native layout for {name}")
            cls[key] = int(fact.group(1))
    # Never let a use-site probe acquire an object-code definition. The
    # compiler checks that no reference survives even for a debug build.
    ir = re.sub(r"^@(?:llvm\.(?:compiler\.)?used|dci_(?:size|align)_\w+) = .*$", "", ir, flags=re.M)
    ir = re.sub(r"^\$__dci_expr_\w+ = comdat .*$", "", ir, flags=re.M)
    ir, count = re.subn(r"^define linkonce_odr (?:dso_local )?([^\n]*@__dci_expr_[^\n]+?) comdat\b",
                        r"define available_externally \1", ir, flags=re.M)
    if count != sum(len(t["members"]) for t in types.values()):
        raise ValueError("incomplete native member LLVM extraction")
    bc = run([compiler, "--target=" + triple, "-x", "ir", "-Xclang", "-disable-llvm-passes",
              "-emit-llvm", "-c", "-o", "-", "-"], ir.encode())
    output = Path(request.output)
    stem = output.stem if re.fullmatch(ID, output.stem) else namespace
    artifact = output.with_name(f"dci-{stem}.bc")
    doc = dict(dci="1.0", kind="abi", source=dict(language="cpp", headers=files),
               target=dict(triple=triple, architecture=arch, pointer_width=64, endianness="little",
                           abi_family="msvc" if windows else "itanium", object_format="coff" if windows else "elf"),
               profile=dict(id="native-members-v1", version="1.0", level="L3", conformance="feature_subset",
                            consumer_modes=["direct"]),
               control_flow=dict(default_boundary="no_unwind"),
               member_code=dict(format="llvm-expression-v1", file=artifact.name, crc32=binascii.crc32(bc),
                                features=features),
               exports=dict(classes=list(types.values()), symbols=[], layouts=[], rejected_symbols=[]))
    output.parent.mkdir(exist_ok=True, parents=True)
    if tracker.methods:
        tracker.overlay(args, output.with_name(f"dci-{stem}.placement"), run)
    artifact.write_bytes(bc)
    output.write_bytes(dcib.encode(doc))
    if request.debug_json:
        Path(request.debug_json).write_text(json.dumps(doc, indent=2), encoding="utf8")
    return 0
