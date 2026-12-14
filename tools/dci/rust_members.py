"""Rust producer for native-members-v1. The application crate is a separate rustc input."""
from __future__ import annotations

import binascii
import hashlib
from pathlib import Path
import re
import shutil
import tempfile

import dci_adapter_rust as rust
import rust_outputs
from dci_validate import member_parameter_plan

SCALARS = set("i8 u8 i16 u16 i32 u32 i64 u64 isize usize bool f32 f64".split())
SMART = {"Box": "std::boxed::Box", "Arc": "std::sync::Arc"}
SHARED = {"Arc"}


def spelling(tokens):
    return re.sub(r"'[a-zA-Z_]\w*", "", "".join(t.value for t in tokens))


def canonical(types, text, context, seen=()):
    """Resolve a closed alias in the module where it was defined."""
    if text.startswith("&"):
        ref = "&mut" if text.startswith("&mut") else "&"
        return ref + canonical(types, text[len(ref):], context, seen)
    if text in SCALARS:
        return text
    outer, bracket, inner = text.partition("<")
    path = types.resolve_path(outer, context)
    if bracket and inner.endswith(">"):
        return "::".join(path) + "<" + canonical(types, inner[:-1], context, seen) + ">"
    alias = types.crate.aliases.get(path)
    if alias and not alias.generic and path not in seen:
        return canonical(types, spelling(alias.target_tokens), path[:-1], (*seen, path))
    if path in types.crate.records:
        return "crate::" + "::".join(path)
    return text


def required(crate, args, types):
    # Preserve explicitly selected view, opaque, active and annotated protocols.
    if (args.emit_views or args.export_active_requests or args.export_instance or args.opaque_type
            or rust.discover_lifecycle_annotations(crate.files)):
        return False
    def managed(text, seen=()):
        text = text.removeprefix("&mut").removeprefix("&")
        if re.match(r"(?:[a-zA-Z_]\w*::)*(?:Box|Arc|MaybeUninit)<", text):
            return True
        if not text.startswith("crate::"):
            return False
        path = types.resolve_path(text, ())
        record = crate.records.get(path)
        if not record or record.generic or path in seen:
            return False
        if path in crate.drop_types or record.tuple_struct or any(not f.public for f in record.fields):
            return True
        return any(managed(canonical(types, spelling(f.type_tokens), path[:-1]), (*seen, path))
                   for f in record.fields)

    selected = {item.removeprefix("crate::") for item in args.item}
    for f in crate.functions:
        if not f.public or f.generic or f.abi.lower() != "rust":
            continue
        if selected and "::".join(f.path) not in selected:
            continue
        if f.path[:-1] in crate.records and managed("crate::" + "::".join(f.path[:-1])):
            return True
        for tokens in [f.return_tokens, *(p.type_tokens for p in f.params)]:
            if managed(canonical(types, spelling(tokens), f.type_context)):
                return True
    return False


class Operations:
    def __init__(self, crate, types, suffix, helpers):
        self.crate, self.types, self.suffix = crate, types, suffix
        self.helpers = helpers
        self.classes, self.functions, self.lines = {}, [], []
        self.sites = set()
        self.tracked = False

    def owner(self, name, native, kind):
        if name in self.classes and self.classes[name]["native"] != native:
            raise ValueError(f"ambiguous Rust owner name {name}")
        self.classes.setdefault(name, dict(name=name, native=native, shared=kind in SHARED, members=[]))
        return name

    def value(self, text, context):
        if text in SCALARS:
            return text
        smart = re.fullmatch(r"(?:[a-zA-Z_]\w*::)*(Box|Arc)<(.+)>", text)
        if smart:
            kind, inner = smart.groups()
            base = self.value(inner, context)
            native = self.native(base)
            return self.owner(kind + "_" + base, f"{SMART[kind]}<{native}>", kind)
        path = self.types.resolve_path(text, context)
        record = self.crate.records.get(path)
        if record is None and len(path) > 1 and path[0] in self.helpers:
            # rustc checks visibility and the exact type against both rlibs.
            return self.owner(path[-1], "::".join(path), "value")
        if record is None or record.generic or not record.public:
            raise ValueError(f"unsupported native Rust owner {text!r}")
        return self.owner(path[-1], "provider::" + "::".join(path), "value")

    def native(self, name):
        return self.classes[name]["native"] if name in self.classes else name

    def operation(self, owner, name, params, result, call):
        drop = call is None
        receiver = params[0]["ownership"] if params and params[0]["name"] == "self" else "static"
        members = self.classes[owner]["members"] if owner else self.functions
        if any(m["name"] == name for m in members):
            raise ValueError(f"duplicate Rust operation {name}")
        site = f"__dci_expr_{member_parameter_plan(params)}{self.suffix}_{len(self.sites)}"
        self.sites.add(site)
        ret = dict(type=result, ownership="owned" if result in self.classes else "copy")
        members.append(dict(name=name, receiver=receiver, params=params, access="public", intrinsic=site,
                            kind="destructor" if drop else "member" if owner else "function",
                            boundary="no_unwind" if drop else "translate", **{"return": ret}))
        if drop:
            self.classes[owner]["lifecycle"] = dict(storage="stable", destruction="operation",
                                                    copy="forbidden", move="transfer", destroy=site)
            self.lines.append(f"""#[no_mangle] pub unsafe fn {site}(slot: *mut *mut {self.native(owner)}) {{
                if let Err(_) = catch_unwind(AssertUnwindSafe(|| drop(Box::from_raw(*slot)))) {{
                    std::process::abort();
                }}
            }}""")
            return
        formals, take, body, arguments = [], [], [], []
        slots, outputs, publish = [], [], []
        for i, p in enumerate(params):
            name, flow = p["type"], p["ownership"]
            ty = self.native(name)
            arg = f"p{i}"
            if flow == "out":
                self.tracked = True
                body.append(f"let mut out{i} = Box::<{ty}>::new_uninit();")
                body.append(f"let addr{i} = out{i}.as_mut_ptr();")
                slots.append(f"Slot::new(addr{i})")
                arguments.append(f"&mut *addr{i}.cast::<std::mem::MaybeUninit<{ty}>>()")
                carrier = f"*mut {ty}" if name in self.classes else ty
                outputs.append(f"{arg}: *mut {carrier}")
                value = f"Box::into_raw(out{i}.assume_init())" if name in self.classes else f"*out{i}.assume_init()"
                publish.append(f"{arg}.write({value});")
            elif name in self.classes:
                formals.append(f"{arg}: *mut *mut {ty}")
                if flow == "move":
                    # Take responsibility for all consumed owners before the
                    # first clone or other operation that might unwind.
                    take.append(f"let owned{i} = Box::from_raw(*{arg});")
                    arguments.append(f"*owned{i}")
                elif flow == "share":
                    arguments.append(f"Clone::clone(&**{arg})")
                else:
                    arguments.append(("&mut " if flow == "borrow_mut" else "&") + f"**{arg}")
            else:
                formals.append(f"{arg}: {ty}")
                arguments.append(arg)
        expr = f"{call}({', '.join(arguments)})"
        if slots:
            body += [f"let mut slots = [{', '.join(slots)}];", "let mut frame = Frame::new(&mut slots);"]
            expr = f"frame.invoke(|| {expr})"
        if result == "void":
            body.append(expr + ";")
        else:
            native = self.native(result)
            carrier = f"*mut {native}" if result in self.classes else native
            formals.append(f"ret: *mut {carrier}")
            body.append(f"let value: {native} = {expr};")
            if result in self.classes:
                body.append("let value = Box::new(value);")
            value = "Box::into_raw(value)" if result in self.classes else "value"
            publish.insert(0, f"ret.write({value});")
        if slots:
            formals.extend(outputs)
            body += ["if !frame.complete() { return -5i32; }", "frame.commit();"]
        body.extend(publish)
        self.lines.append(f"""#[no_mangle] pub unsafe fn {site}({', '.join(formals)}) -> i32 {{
            {' '.join(take)}
            match catch_unwind(AssertUnwindSafe(move || {{
                {' '.join(body)}
                0i32
            }})) {{
                Ok(status) => status,
                Err(payload) => {{ discard_panic(payload); -3 }}
            }}
        }}""")

    def add(self, function):
        if function.generic or function.variadic:
            raise ValueError("expected a closed Rust operation")
        owner = ""
        if function.path[:-1] in self.crate.records:
            owner = self.value("::".join(function.path[:-1]), ())
        args = []
        for p in function.params:
            text = canonical(self.types, spelling(p.type_tokens), function.type_context)
            out = re.fullmatch(r"&mut(?:(?:std|core)::mem::)?MaybeUninit<(.+)>", text)
            if out:
                ty = self.value(out[1], function.type_context)
                args.append(dict(name=p.name, type=ty, ownership="out"))
                continue
            ref = "&mut" if text.startswith("&mut") else "&" if text.startswith("&") else ""
            ty = self.value(text[len(ref):], function.type_context)
            if ty in SCALARS:
                if ref:
                    raise ValueError("scalar references require a measured direct call")
                flow = "copy"
            elif ref:
                flow = "borrow_mut" if ref == "&mut" else "borrow"
            else:
                flow = "share" if self.classes[ty]["shared"] else "move"
            args.append(dict(name=p.name, type=ty, ownership=flow))
        result = canonical(self.types, spelling(function.return_tokens), function.type_context)
        ty = "void" if result in ("", "()") else self.value(result, function.type_context)
        self.operation(owner, function.name, args, ty, "provider::" + "::".join(function.path))

    def source(self):
        if self.tracked:
            self.lines.append(rust_outputs.support(self.suffix))
        for name, cls in self.classes.items():
            if cls["shared"]:
                borrow = dict(name="self", type=name, ownership="borrow")
                self.operation(name, "retain", [borrow], name, "Clone::clone")
            param = dict(name="self", type=name, ownership="borrow_mut")
            self.operation(name, "drop", [param], "void", None)
            for label, query in (("size", "size_of"), ("alignment", "align_of")):
                self.lines.append(f'#[no_mangle] pub fn dci_{label}_{name}()->usize {{'
                                  f'std::mem::{query}::<{cls["native"]}>() }}')
        return "\n".join(["""extern crate provider;
use std::panic::{catch_unwind, AssertUnwindSafe};
fn discard_panic(p: Box<dyn std::any::Any + Send>) {
    if let Err(second) = catch_unwind(AssertUnwindSafe(move || drop(p))) {
        std::mem::forget(second);
    }
}""", *self.lines])

    def expressions(self, ir):
        aliases = rust.llvm_aliases(ir)
        for name, cls in self.classes.items():
            for label in ("size", "alignment"):
                probe = rust.llvm_resolve_alias(f"dci_{label}_{name}", aliases)
                cls[label] = rust.constant_return(ir, probe)
                if not cls[label]:
                    raise rust.RustAdapterError(f"zero-sized owner {name} is not supported")
        # Expressions are inlined into the consuming unit. No DCI entry point
        # or layout probe is exported by either native object.
        ir = re.sub(r"^define [^\n]*@dci_(?:size|alignment)_\w+\([^\n]*\n.*?^\}\n", "", ir, flags=re.M | re.S)
        ir = re.sub(r"^@dci_(?:size|alignment)_\w+ = .*", "", ir, flags=re.M)
        def inline(match):
            self.sites.remove(match[2])
            return f"define available_externally {match[1]}@{match[2]}{match[3]} alwaysinline"
        ir = re.sub(r"^define (?:dso_local )?([^@\n]*)@(__dci_expr_\w+)(\([^\n]*\)(?: unnamed_addr)?)",
                    inline, ir, flags=re.M)
        if self.sites:
            raise rust.RustAdapterError(f"missing native Rust expressions: {sorted(self.sites)}")
        return ir


def extract(root, crate, name, rustc, identity, target, edition, rustc_args, args, cargo=None):
    triple = target.triple
    if not triple.startswith("x86_64-") or not ("msvc" in triple or "linux" in triple):
        raise rust.RustAdapterError(f"unsupported native member target: {triple}")
    output = Path(args.output).resolve()
    helpers = rust_outputs.helpers(args.helper_rlib)
    if name in helpers or "provider" in helpers:
        raise rust.RustAdapterError("Rust output helper conflicts with the provider crate")
    dependencies = []
    digest = hashlib.sha256(repr((name, identity, triple, list(rustc_args),
                                 [p.read_bytes() for p in crate.files])).encode())
    for helper, (rlib, helper_ir) in sorted(helpers.items()):
        dependencies.extend(["--extern", f"{helper}={rlib}", "-L", f"dependency={rlib.parent}"])
        digest.update(helper_ir.read_bytes())
    aliases = set(helpers)
    if cargo:
        aliases.update(cargo.externs)
        digest.update(repr((cargo.provenance["package_id"], cargo.provenance["features"],
                            cargo.provenance["lock_sha256"])).encode())
        # Edits to path dependencies need not change Cargo.lock. Pair the
        # registry with the actual compiled inputs, including such edits.
        for unit in sorted(cargo.libraries, key=lambda unit: unit.library.name):
            with unit.library.open("rb") as library:
                while chunk := library.read(1 << 20):
                    digest.update(chunk)
        rustc_args = rust.CargoRustcArgs([*cargo.args, *rustc_args], cargo.environment)
    suffix = digest.hexdigest()[:16]
    ops = Operations(crate, rust.TypeSystem(crate, target, name), suffix, aliases)
    rejected = []
    selected = {item.removeprefix("crate::") for item in args.item}
    for f in crate.functions:
        path = "::".join(f.path)
        if not f.public or f.path == ("main",) or (args.item and path not in selected):
            continue
        selected.discard(path)
        try:
            ops.add(f)
        except ValueError as exc:
            rejected.append(dict(name=path, selector=path, reason=str(exc)))
    if selected:
        raise rust.RustAdapterError(f"unknown Rust items: {sorted(selected)}")
    if (args.deny_rejected and rejected) or not (ops.classes or ops.functions):
        raise rust.RustAdapterError(f"rejected Rust operations: {rejected}")
    source = ops.source()
    if helpers and not ops.tracked:
        raise rust.RustAdapterError("--helper-rlib requires a MaybeUninit output")
    if any("panic=abort" in arg for arg in rustc_args):
        raise rust.RustAdapterError("native Rust owners require -Cpanic=unwind")
    discovered = []
    expression_deps = list(dependencies)
    if cargo:
        if ops.tracked:
            discovered = cargo.output_dependencies()
        for alias, library in cargo.externs.items():
            expression_deps.extend(["--extern", f"{alias}={library}"])
        for flag, path in zip(cargo.args, cargo.args[1:]):
            if flag == "-L":
                expression_deps.extend([flag, path])
    with tempfile.TemporaryDirectory(prefix="dci-rust-owners-") as work:
        temp = Path(work)
        env = rust.probe_environment(root, temp, rustc_args)
        def run(*command):
            return rust.run_checked(command, cwd=temp, env=env, timeout=300)
        native = Path(args.native_lib_out).resolve() if args.native_lib_out else output.with_suffix(".a")
        native.parent.mkdir(parents=True, exist_ok=True)
        library = name + ".lib" if "msvc" in triple else f"lib{name}.a"
        if args.provider_rlib:
            provider = Path(args.provider_rlib).resolve(strict=True)
            if ops.tracked:
                ir_path = provider.with_name(name + ".ll")
                archive = provider.with_name(library)
                if not ir_path.is_file() or not archive.is_file():
                    raise rust.RustAdapterError("out requires matching --emit=llvm-ir,link and --crate-type=rlib,staticlib "
                                                "next to --provider-rlib")
            elif args.native_lib_out:
                raise rust.RustAdapterError("supply the matching native archive when using --provider-rlib")
        else:
            provider = temp / f"lib{name}.rlib"
            flags = []
            if ops.tracked:
                flags = ["-Copt-level=0", "-Ccodegen-units=1", "-Cno-prepopulate-passes", "--emit=llvm-ir,link"]
                ir_path = temp / f"{name}.ll"
            if args.cargo_build_info:
                flags.append("--print=native-static-libs")
            compiled = run(rustc, str(root), "--crate-name", name, "--crate-type=rlib,staticlib", "--edition", edition,
                "--target", triple, "-Cpanic=unwind", *rustc_args, *dependencies, *flags, "--out-dir", str(temp))
            archive = temp / library
        (temp / "expressions.rs").write_text(source, encoding="utf8")
        run(rustc, "expressions.rs", "--crate-name", f"dci_{suffix}", "--crate-type=lib", "--edition=2021",
            "--target", triple, "--extern", "provider=" + str(provider), *expression_deps, "-Cpanic=unwind", "-Copt-level=1",
            "-Ccodegen-units=1", "--emit=llvm-ir", "-o", "ops.ll")
        ir = ops.expressions((temp / "ops.ll").read_text(encoding="utf8"))
        (temp / "inline.ll").write_text(ir, encoding="utf8")
        run(shutil.which("clang") or "clang", "--target=" + triple, "-x", "ir", "-Xclang", "-disable-llvm-passes",
            "-emit-llvm", "-c", "inline.ll", "-o", "inline.bc")
        bc = (temp / "inline.bc").read_bytes()
        if ops.tracked:
            inputs = {name: ir_path, **{helper: ir for helper, (_, ir) in helpers.items()}}
            originals = [provider, archive, *inputs.values(), *(rlib for rlib, _ in helpers.values())]
            if native in originals:
                raise rust.RustAdapterError("output archive would overwrite a Rust instrumentation input")
            writers = rust_outputs.instrument_archive(run, temp, rustc, inputs, archive, native, suffix, triple, discovered)
            if cargo:
                cargo.provenance["output_writers"] = writers
        elif not args.provider_rlib:
            shutil.copyfile(archive, native)
    artifact = output.with_name(f"dci-{suffix}.bc")
    document = dict(dci="1.0", kind="abi",
                    source=dict(language="rust", compiler=identity, crate_name=name, edition=edition,
                                crate_root=str(root), adapter=dict(name=rust.ADAPTER_NAME, version=rust.ADAPTER_VERSION)),
                    target=dict(triple=triple, architecture=target.architecture, pointer_width=target.pointer_width,
                                endianness=target.endianness, abi_family=target.abi_family, object_format=target.object_format),
                    profile=dict(id="native-members-v1", version="1.0", level="L3", conformance="feature_subset",
                                 consumer_modes=["direct"]),
                    control_flow=dict(default_boundary="no_unwind"),
                    member_code=dict(format="llvm-expression-v1", file=artifact.name, crc32=binascii.crc32(bc)),
                    exports=dict(classes=list(ops.classes.values()), operations=ops.functions,
                                 symbols=[], layouts=[], rejected_symbols=rejected))
    if cargo:
        document["source"]["cargo"] = cargo.provenance | dict(
            requested_features=args.features, no_default_features=args.no_default_features,
            offline=args.offline, locked=args.locked)
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_bytes(bc)
    rust.write_contract(document, output, Path(args.debug_json_out) if args.debug_json_out else None)
    if cargo and args.cargo_build_info:
        cargo.write_build_info(args.cargo_build_info, compiled.stderr, bitcode=artifact.name)
    print(f"Rust DCI adapter OK: {output} ({len(ops.classes)} owners, {len(rejected)} rejected)")
    return 0
