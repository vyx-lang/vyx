#!/usr/bin/env python3
"""Built-in DCI SDK commands, registered on the plugin registry.

Pure extract-method refactor from ``dci.py`` — outputs, exit codes and error
messages are byte-identical.  New code should add commands through
``dci_plugin.register_command`` instead of editing the CLI core.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import subprocess
from typing import Any

try:
    from dci_plugin import (
        ADAPTERS, COMMANDS, CommandPlugin, DciCliError, adapter_option_conflicts,
        add_adapter_parameters, register_command, snapshot,
    )
except ImportError:  # installed as a package / imported as tools.dci.*
    from tools.dci.dci_plugin import (  # type: ignore
        ADAPTERS, COMMANDS, CommandPlugin, DciCliError, adapter_option_conflicts,
        add_adapter_parameters, register_command, snapshot,
    )

try:
    import dcib
    import dci_validate
    import dci_obligations
    import cpp_toolchains
except ImportError:
    from tools.dci import dcib, dci_validate, dci_obligations, cpp_toolchains  # type: ignore


TOOL_DIR = Path(__file__).resolve().parent
DEFAULT_SCHEMA = TOOL_DIR / "schema" / "dci-1.0.schema.json"


def load_contract(path: Path) -> Any:
    if not path.is_file():
        raise DciCliError(f"contract not found: {path}")
    if path.suffix.lower() == ".dcib":
        try:
            return dcib.decode(path.read_bytes())
        except dcib.DcibError as exc:
            raise DciCliError(f"invalid DCIB contract {path}: {exc}") from exc
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DciCliError(f"invalid JSON contract {path}: {exc}") from exc


def load_validated_contract(path: Path) -> dict:
    document = load_contract(path)
    schema = json.loads(DEFAULT_SCHEMA.read_text(encoding="utf-8"))
    errors = dci_validate.schema_errors(schema, document)
    if not errors:
        errors = dci_validate.semantic_errors(document, strict=True)
    if errors:
        raise ValueError("invalid measured contract:\n" + "\n".join(errors))
    return document


def write_json(path: Path, document: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _contract_summary(path: Path, document: Any) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise DciCliError(f"contract root must be an object: {path}")
    profile = document.get("profile") if isinstance(document.get("profile"), dict) else {}
    source = document.get("source") if isinstance(document.get("source"), dict) else {}
    exports = document.get("exports") if isinstance(document.get("exports"), dict) else {}
    target_value = profile.get("target", document.get("target", ""))
    if isinstance(target_value, dict):
        target_value = target_value.get("triple", target_value.get("name", ""))

    def count(name: str) -> int:
        value = exports.get(name)
        return len(value) if isinstance(value, list) else 0

    producer = document.get("producer") if isinstance(document.get("producer"), dict) else {}
    compiler = source.get("compiler")
    if not isinstance(compiler, dict):
        compiler = producer.get("compiler") if isinstance(producer, dict) else {}
    if not isinstance(compiler, dict):
        compiler = {}
    flags = compiler.get("flags")
    if not isinstance(flags, list):
        flags = []

    return {
        "path": str(path),
        "format": "dcib" if path.suffix.lower() == ".dcib" else "json",
        "dci": document.get("dci", ""),
        "kind": document.get("kind", ""),
        "target": target_value,
        "profile": profile.get("name", profile.get("id", "")),
        "source_language": source.get("language", ""),
        "compiler_vendor": compiler.get("vendor", compiler.get("name", "")),
        "compiler_version": compiler.get("version", ""),
        "compiler_triplet": compiler.get("target_triplet", ""),
        "compiler_flags": flags,
        "layouts": count("layouts"),
        "symbols": count("symbols"),
        "dispatch_tables": count("dispatch_tables") or count("vtables"),
        "type_aliases": count("type_aliases") or count("aliases"),
        "rejected_symbols": count("rejected_symbols"),
    }


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

def command_validate(args: argparse.Namespace) -> int:
    schema_path = Path(args.schema).expanduser()
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DciCliError(f"cannot load DCI schema {schema_path}: {exc}") from exc
    failed = False
    loaded: list[tuple[str, dict[str, Any]]] = []
    for raw_path in args.contracts:
        path = Path(raw_path).expanduser()
        document = load_contract(path)
        if isinstance(document, dict):
            loaded.append((str(path), document))
        errors = dci_validate.schema_errors(schema, document)
        if isinstance(document, dict):
            errors.extend(dci_validate.semantic_errors(document, args.strict))
        if errors:
            failed = True
            print(f"DCI validation failed: {path}", file=sys.stderr)
            for error in errors:
                print(f"  {error}", file=sys.stderr)
        else:
            print(f"DCI validation OK: {path}")
    graph_errors = dci_obligations.validate_graph(loaded, check_local=False)
    if graph_errors:
        failed = True
        print("DCI cross-contract obligation validation failed:", file=sys.stderr)
        for error in graph_errors:
            print(f"  {error}", file=sys.stderr)
    return 1 if failed else 0


def command_inspect(args: argparse.Namespace) -> int:
    path = Path(args.contract).expanduser()
    document = load_contract(path)
    if args.full:
        print(json.dumps(document, ensure_ascii=False, indent=2))
        return 0
    summary = _contract_summary(path, document)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    print(f"DCI contract: {summary['path']}")
    for key in (
        "format",
        "dci",
        "kind",
        "target",
        "profile",
        "source_language",
        "compiler_vendor",
        "compiler_version",
        "compiler_triplet",
        "compiler_flags",
        "layouts",
        "symbols",
        "dispatch_tables",
        "type_aliases",
        "rejected_symbols",
    ):
        value = summary[key]
        if key == "compiler_flags":
            value = " ".join(value) if value else "(none)"
        print(f"  {key.replace('_', ' ')}: {value}")
    return 0


def command_encode(args: argparse.Namespace) -> int:
    source = Path(args.input).expanduser()
    output = Path(args.output).expanduser()
    document = load_contract(source)
    dcib.validate_cjson_compatible(document)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(dcib.encode(document))
    print(f"DCIB encoded: {output}")
    return 0


def command_decode(args: argparse.Namespace) -> int:
    source = Path(args.input).expanduser()
    output = Path(args.output).expanduser()
    write_json(output, load_contract(source))
    print(f"DCIB decoded: {output}")
    return 0


def command_doctor(args: argparse.Namespace) -> int:
    failed = False
    print(f"Python: {sys.executable} ({sys.version.split()[0]})")
    print(f"Schema: {DEFAULT_SCHEMA}")
    if not DEFAULT_SCHEMA.is_file():
        print("  error: schema is missing", file=sys.stderr)
        failed = True
    try:
        from sdk_adapters import canonical_target
    except ImportError:
        from tools.dci.sdk_adapters import canonical_target  # type: ignore
    try:
        from dci_plugin import ADAPTERS, adapter_request
    except ImportError:
        from tools.dci.dci_plugin import (  # type: ignore
            ADAPTERS, adapter_request,
        )
    language = args.language
    plugin = ADAPTERS.get(language)
    if plugin is None:
        raise DciCliError(
            f"no adapter registered for --language {language!r}; "
            f"registered: {', '.join(sorted(ADAPTERS))}"
        )
    if plugin.doctor is None:
        raise DciCliError(f"the {language} Adapter has no doctor entry point")
    rejection = adapter_option_conflicts(language, getattr(args, "raw_argv", ()))
    if rejection:
        raise DciCliError(rejection)
    request = adapter_request(
        args, language=language, target=canonical_target(args.triplet)
    )
    rc = plugin.doctor(request)
    return 1 if (failed or rc != 0) else 0


def command_plugins(args: argparse.Namespace) -> int:
    info = snapshot()
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    print(f"DCI SDK {info['sdk_version']} (contract format {info['contract_format']})")
    print("language adapters (--language):")
    for lang, meta in info["adapters"].items():
        print(f"  {lang:<10} [{meta['origin']}]")
    print("commands:")
    for name, meta in info["commands"].items():
        print(f"  {name:<10} [{meta['origin']}] {meta['help']}")
    print("stub compile backends:")
    for name, meta in info["stub_backends"].items():
        langs = ",".join(meta["languages"])
        print(f"  {name:<10} [{meta['origin']}] languages: {langs}")
    if info["external_plugins"]:
        print("external plugins loaded:")
        for origin in info["external_plugins"]:
            print(f"  {origin}")
    else:
        print("external plugins loaded: (none)")
    print("extend the SDK: see tools/dci/EXTENDING.md")
    return 0


register_command(CommandPlugin(
    name="validate",
    aliases=("check",),
    help="validate JSON or DCIB contracts",
    add_arguments=lambda sub: (
        sub.add_argument("contracts", nargs="+"),
        sub.add_argument("--schema", default=str(DEFAULT_SCHEMA)),
        sub.add_argument("--strict", action="store_true"),
    ),
    handler=command_validate,
))

register_command(CommandPlugin(
    name="inspect",
    aliases=("info",),
    help="show contract metadata and export counts",
    add_arguments=lambda sub: (
        sub.add_argument("contract"),
        sub.add_argument("--json", action="store_true",
                         help="emit the summary as JSON"),
        sub.add_argument("--full", action="store_true",
                         help="decode and print the complete document"),
    ),
    handler=command_inspect,
))

register_command(CommandPlugin(
    name="encode",
    help="encode diagnostic JSON as canonical DCIB",
    add_arguments=lambda sub: (
        sub.add_argument("input"),
        sub.add_argument("output"),
    ),
    handler=command_encode,
))

register_command(CommandPlugin(
    name="decode",
    help="decode DCIB as readable JSON",
    add_arguments=lambda sub: (
        sub.add_argument("input"),
        sub.add_argument("output"),
    ),
    handler=command_decode,
))

def _add_doctor_arguments(sub) -> None:
    """`dci doctor` exposes the parameters the adapters flagged for probing."""
    sub.add_argument(
        "--language", choices=sorted(ADAPTERS) or ("cpp", "rust", "zig"), default="cpp",
        help="source language Adapter to verify (default: cpp)",
    )
    add_adapter_parameters(sub, doctor=True)


register_command(CommandPlugin(
    name="doctor",
    help="verify Adapter prerequisites",
    add_arguments=_add_doctor_arguments,
    handler=command_doctor,
))

register_command(CommandPlugin(
    name="plugins",
    help="list registered adapters, commands and stub backends",
    add_arguments=lambda sub: sub.add_argument(
        "--json", action="store_true", help="emit the registry snapshot as JSON"),
    handler=command_plugins,
))

assert COMMANDS  # built-ins registered on import

def command_convert(args) -> int:
    try:
        try:
            from . import converter
        except ImportError:
            import converter
        contract = Path(args.contract).resolve()
        output = Path(args.output).resolve()
        report = Path(args.report).resolve() if args.report else None
        if output == contract or report in {contract, output}:
            raise ValueError("Converter output/report must not replace the input contract or each other")
        document = load_validated_contract(contract)
        import os
        relative_contract = Path(os.path.relpath(contract, output.parent)).as_posix()
        source, rejected = converter.emit_import(document, args.module, relative_contract, args.header)
        for item in rejected:
            print(f'Converter: {item["selector"]}: {item["reason"]}', file=sys.stderr)
        if args.deny_rejected and rejected:
            return 1
        converter.write_definition(output, source, force=args.force)
        if report:
            write_json(report, {"module": args.module, "contract": str(contract), "rejected": rejected})
    except (OSError, ValueError, KeyError, TypeError, dci_validate.DciValidationError) as exc:
        raise DciCliError(f"DCI conversion failed: {exc}") from exc
    print(f"converted {contract} -> {output}")
    return 0


register_command(CommandPlugin(
    name="convert", aliases=("converter", "convertor"),
    help="convert a measured contract to editable Vyx extern dci definitions",
    add_arguments=lambda sub: (
        sub.add_argument("contract"), sub.add_argument("--module", required=True),
        sub.add_argument("-o", "--output", required=True),
        sub.add_argument("--header", action="append", default=[], help="cpp_include header for native Stub compilation; repeatable"),
        sub.add_argument("--report", help="write unsupported host declarations as a diagnostic report"),
        sub.add_argument("--deny-rejected", action="store_true"),
        sub.add_argument("--force", action="store_true", help="explicitly overwrite an existing Vyx definition")),
    handler=command_convert,
))


def command_cpp_import(args) -> int:
    try:
        try:
            from . import cpp_auto_import
        except ImportError:
            import cpp_auto_import
        cpp_auto_import.prepare(args.manifest, args.target, args.jobs, args.force, args.build_context, args.imports)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise DciCliError(f"C++ export preparation failed: {exc}") from exc
    return 0


register_command(CommandPlugin(
    name="cpp-import", help="prepare measured C++ imports through the Adapter/Converter pipeline",
    add_arguments=lambda sub: (
        sub.add_argument("manifest"), sub.add_argument("--target", required=True),
        sub.add_argument("--import", dest="imports", action="append", help="prepare a named import independently of build-time dci_imports"),
        sub.add_argument("-j", "--jobs", type=int, default=4),
        sub.add_argument("--build-context", help="effective target inputs emitted by vyxc build"),
        sub.add_argument("--force", action="store_true")),
    handler=command_cpp_import,
))


def command_project_cpp(args):
    try:
        from . import cpp_projection
    except ImportError:
        import cpp_projection
    try:
        return cpp_projection.build(args)
    except (OSError, ValueError) as exc:
        raise DciCliError(f"C++ projection failed: {exc}") from exc


register_command(CommandPlugin(
    name="project-cpp", help="materialize native C++ shared-object and value operations for the C++ Adapter",
    add_arguments=lambda sub: (
        sub.add_argument("--header", required=True, action="append"),
        sub.add_argument("--namespace", required=True),
        sub.add_argument("--prefix", required=True),
        sub.add_argument("--output-dir", required=True),
        sub.add_argument("inputs", nargs="+")),
    handler=command_project_cpp,
))


def command_class_stub(args):
    try:
        from . import class_stub
    except ImportError:
        import class_stub
    try:
        return class_stub.build(args)
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError, dci_validate.DciValidationError) as exc:
        raise DciCliError(f"class bridge generation failed: {exc}") from exc


register_command(CommandPlugin(
    name="class-stub", help="compile a producer-side C++ class bridge and generate its owning Vyx module",
    add_arguments=lambda sub: (
        sub.add_argument("contract"), sub.add_argument("--header", required=True),
        sub.add_argument("--class", dest="classes", action="append", required=True),
        sub.add_argument("--override", action="append", default=[], metavar="CLASS.METHOD=CALLBACK"),
        sub.add_argument("--virtual", dest="virtuals", action="append", default=[], metavar="CLASS.METHOD",
                         help="generate a typed Vyx override for a measured virtual method"),
        sub.add_argument("--resource", action="append", default=[], metavar="CLASS=RELEASE"),
        sub.add_argument("--compiler", required=True), sub.add_argument("--module", required=True),
        sub.add_argument("--output-dir", required=True)),
    handler=command_class_stub,
))

def command_rust_trait_stub(args):
    try:
        from .rust_trait_stub import build
    except ImportError:
        from rust_trait_stub import build
    try:
        return build(args, load_validated_contract(Path(args.contract)))
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        raise DciCliError(f"Rust trait bridge generation failed: {error}") from error


register_command(CommandPlugin(
    name="rust-trait-stub", help="compile a Rust trait implementation forwarding to Vyx callbacks",
    add_arguments=lambda sub: (
        sub.add_argument("contract"), sub.add_argument("--producer", required=True),
        sub.add_argument("--function", required=True), sub.add_argument("--compiler", default="rustc"),
        sub.add_argument("--compiler-arg", action="append", default=[]), sub.add_argument("--module", required=True),
        sub.add_argument("--output-dir", required=True)),
    handler=command_rust_trait_stub,
))

def command_open_functions(args):
    try:
        from .open_functions import materialize
    except ImportError:
        from open_functions import materialize
    try:
        return materialize(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise DciCliError(f"open DCI function instantiation failed: {error}") from error


register_command(CommandPlugin(
    name="close-functions", help="materialize Vyx call-site requests as a C++ object or Rust static library",
    add_arguments=lambda sub: (
        sub.add_argument("--requests", action="append", required=True),
        sub.add_argument("--provider", required=True), sub.add_argument("--lang", choices=("cpp", "rust"), required=True),
        sub.add_argument("--target", required=True), sub.add_argument("--compiler", required=True),
        sub.add_argument("--compiler-arg", action="append", default=[]), sub.add_argument("-o", "--output", required=True)),
    handler=command_open_functions,
))
