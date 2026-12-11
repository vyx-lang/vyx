"""Compile a concrete Rust trait implementation forwarding to Vyx C callbacks."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from .converter import VYX_RESERVED
    from .dci_adapter_rust import rustc_identity
    from .stub_callbacks import CallbackMethod, callback_trait
else:
    from converter import VYX_RESERVED
    from dci_adapter_rust import rustc_identity
    from stub_callbacks import CallbackMethod, callback_trait


def identifier(name):
    if not re.fullmatch(r"[A-Za-z_]\w*", name, re.ASCII) or name in VYX_RESERVED:
        raise ValueError(f"unsupported public identifier: {name}")
    return name


def scalar(value):
    if value is None:
        return "void"
    ty = value["type"]
    if (value["ownership"] != "copy" or ty["kind"] != "primitive"
            or ty.get("reference", "value") != "value" or ty["name"] not in {"i32", "u32", "i64", "u64", "f32", "f64"}):
        raise ValueError("Rust trait bridge requires scalar arguments and results")
    return ty["name"]


def singleton(rows, what):
    if len(rows) != 1:
        raise ValueError(f"expected one {what}, found {len(rows)}")
    return rows[0]


def generate(doc, module, selected, symbol):
    exports = doc["exports"]
    entry = singleton([s for s in exports["symbols"] if s["name"] == selected and s["kind"] == "function"], selected)
    name = identifier(selected.split("::")[-1])
    path = "::".join(identifier(part) for part in selected.split("::"))
    if (entry["visibility"] != "public" or entry.get("control_flow", {}).get("unwind") != "no_unwind"
            or entry["abi"]["variadic"]):
        raise ValueError("expected a public no-unwind Rust function")
    dynamic = [(i, p) for i, p in enumerate(entry["params"]) if p["type"].get("metadata_kind") == "vtable"]
    index, param = singleton(dynamic, "borrowed dyn trait argument")
    owner = param["type"]["name"]
    mutable = param["ownership"] == "borrow_mut"
    if (param["ownership"] not in {"borrow", "borrow_mut"} or param["type"].get("nullable") is not False
            or not param["type"].get("wide")):
        raise ValueError("expected a non-null borrowed Rust trait object")
    layout = singleton([l for l in exports["layouts"] if l["type_name"] == owner
                        and l.get("rust", {}).get("kind") == "trait"], "trait layout")
    rust_path = layout["rust"]["path"].removeprefix("crate::")
    trait = "::".join(identifier(part) for part in rust_path.split("::"))
    table = singleton([t for t in exports["dispatch_tables"]
                       if t["class_name"] == owner and t["base_class"] == owner], "trait dispatch table")
    members = [e for e in table["entries"] if e["kind"] == "method"]
    if not members:
        raise ValueError("empty Rust trait dispatch table")
    rust_params, fields, methods = ["context: *mut core::ffi::c_void"], [], []
    vyx_params, actuals = ["context: rawptr"], ["cb.context"]
    vyx_fields = ["pub context: rawptr"]
    field_values, callbacks = ["context"], []
    for slot in members:
        method = singleton([s for s in exports["symbols"] if s.get("owner") == owner and s["is_virtual"]
                            and s["link_name"] == slot["link_name"]], "trait method")
        receiver = method["abi"]["receiver"]["ownership"]
        if receiver not in {"borrow", "borrow_mut"}:
            raise ValueError("unsupported trait receiver")
        m = identifier(method["member_name"])
        params = tuple(scalar(v) for v in method["params"])
        result = scalar(method["return"])
        callback = CallbackMethod(m, params, result, receiver == "borrow_mut")
        callbacks.append(callback)
        returned = "()" if result == "void" else result
        field = callback.field
        callback_params = ", ".join(["*mut core::ffi::c_void", *params])
        field_type = f'extern "C" fn({callback_params}) -> {returned}'
        fields.append(f"{field}: {field_type}")
        rust_params.append(fields[-1])
        field_values.append(field)
        vyx_fields.append(f"pub {field}: {callback.callback_type}")
        vyx_params.append(vyx_fields[-1].removeprefix("pub "))
        actuals.append("cb." + field)
        signature = ", ".join(["&mut self" if callback.mutable else "&self", *callback.formals])
        call = ", ".join(["self.context", *callback.actuals])
        methods.append(f"fn {m}({signature}) -> {returned} {{ (self.{field})({call}) }}")
    contract = trait.split("::")[-1]
    struct = contract + "Callbacks"
    public, forwarded, typed, typed_args = [], [], [], []
    for i, value in enumerate(entry["params"]):
        if i == index:
            public.append(f"cb: &{struct}")
            forwarded.append("&mut cb" if mutable else "&cb")
            typed.append("state: &mut T" if mutable else "state: &T")
            typed_args.append("&cb")
        else:
            t = scalar(value)
            p = f"a{i}: {t}"
            rust_params.append(p)
            vyx_params.append(p)
            public.append(p)
            actuals.append(f"a{i}")
            forwarded.append(f"a{i}")
            typed.append(p)
            typed_args.append(f"a{i}")
    result = scalar(entry["return"])
    returned = "()" if result == "void" else result
    rust = ["struct Callback { context: *mut core::ffi::c_void, " + ", ".join(fields) + " }",
            f"impl producer::{trait} for Callback {{", *methods, "}",
            f'#[unsafe(no_mangle)] pub extern "C" fn {symbol}({", ".join(rust_params)}) -> {returned} {{',
            "    let " + ("mut " if mutable else "") + "cb = Callback { " + ", ".join(field_values) + " };",
            f'    producer::{path}({", ".join(forwarded)})', "}"]
    action = "return " if result != "void" else ""
    vyx = [f"module {module};", "pub struct " + struct + " { " + ", ".join(vyx_fields) + " }",
           'extern "C" {', f'    fn {symbol}({", ".join(vyx_params)}) -> {result};', "}",
           f'pub fn {name}({", ".join(public)}) -> {result} {{ {action}{symbol}({", ".join(actuals)}); }}']
    vyx.extend(callback_trait(contract, callbacks, symbol))
    entries = ["context: ptr_from_ref(state) as rawptr", *(f"{m.field}: {m.entry(symbol)}" for m in callbacks)]
    vyx.append(f"""pub fn {name}_with<T>({", ".join(typed)}) -> {result} where T: {contract} {{
    let cb = {struct} {{ {", ".join(entries)} }};
    {action}{name}({", ".join(typed_args)});
}}""")
    return "\n".join(rust) + "\n", "\n".join(vyx) + "\n"


def build(args, doc):
    if (doc["source"]["language"] != "rust" or "stub" not in doc["profile"]["consumer_modes"]
            or doc.get("obligations") or doc["profile"].get("obligation_mode") == "required"):
        raise ValueError("expected a Rust stub contract without outstanding obligations")
    for component in args.module.split("."):
        identifier(component)
    if rustc_identity(args.compiler)["build"] != doc["source"]["compiler"]["build"]:
        raise ValueError("Rust compiler revision differs from the measured producer")
    blob = json.dumps([doc, args.module, args.function], sort_keys=True).encode()
    symbol = "vyxdci_trait_" + hashlib.sha256(blob).hexdigest()[:24]
    rust, vyx = generate(doc, args.module, args.function, symbol)
    out = Path(args.output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    target = doc["target"]["triple"]
    crate = identifier(doc["source"]["crate_name"])
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        tmp = Path(tmp)
        rlib = tmp / f"lib{crate}.rlib"
        target_args = ["--target", target, "-Cpanic=abort", "-Copt-level=2"]
        subprocess.run([args.compiler, str(Path(args.producer).resolve(strict=True)), "--crate-type=rlib",
                        "--crate-name", crate, "--edition", doc["source"]["edition"], *target_args,
                        *args.compiler_arg, "-o", rlib], check=True)
        src, archive = tmp / "bridge.rs", tmp / (symbol + ".a")
        src.write_text(rust, encoding="utf8")
        subprocess.run([args.compiler, src, "--crate-type=staticlib", "--crate-name", symbol, "--edition=2021",
                        *target_args, "--extern", f"producer={rlib}", "-o", archive], check=True)
        interface = tmp / "api.vyx"
        interface.write_text(vyx, encoding="utf8")
        archive.replace(out / archive.name)
        interface.replace(out / (args.module + ".vyx"))
    print(out / archive.name)
    return 0
