"""Materialize C++ operations whose receiver or return needs native storage.

A projection is trusted producer source, like a template instantiation request.
The producer compiler resolves the public members and constructs native values.
Only the ordinary C++ Adapter can measure the resulting entry points and only
the Converter emits consumer declarations. This module knows neither ABI.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

try:
    import tomllib
except ImportError:
    import tomli as tomllib

try:
    from .cpp_materialize import PRIMITIVES
except ImportError:
    from cpp_materialize import PRIMITIVES


SCALARS = {name: spelling for name, spelling in PRIMITIVES.items() if name not in ("char", "bool", "void")}
SCALARS.update({"rawptr": "void*", "*u8": "const unsigned char*"})
IDENT = r"[A-Za-z_]\w*"


def identifier(name):
    if not isinstance(name, str) or not re.fullmatch(IDENT, name) or name.startswith("dci_"):
        raise ValueError(f"invalid or reserved identifier {name!r}")
    return name


def expression(value):
    if not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n;#"):
        raise ValueError(f"expected one C++ expression, got {value!r}")
    return value


def table(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name}: expected a TOML table")
    return value


def arguments(items):
    names = set()
    if not isinstance(items, list):
        raise ValueError("args must be an array of name:type entries")
    for item in items:
        if not isinstance(item, str):
            raise ValueError(f"expected name:type, got {item!r}")
        name, _, ty = item.partition(":")
        identifier(name)
        if name in names or not ty:
            raise ValueError(f"invalid or duplicate argument {item!r}")
        names.add(name)
        yield name, ty


SUPPORT = r"""
#include <algorithm>
#include <exception>
#include <memory>
#include <string>
#include <vector>
#include <span>
#include <utility>
#include <cstring>
#include <stdexcept>

namespace {
thread_local char dci_error[4096]{};
int dci_fail(int status, const char* message) noexcept {
    const auto n = (std::min)(sizeof(dci_error) - 1, std::strlen(message));
    std::memcpy(dci_error, message, n);
    dci_error[n] = '\0';
    return status;
}
const char* text(const unsigned char* data) {
    if (!data) throw std::invalid_argument("null string");
    return reinterpret_cast<const char*>(data);
}
}
"""


class Projection:
    def __init__(self, headers, namespace, prefix, aliases):
        if not all(re.fullmatch(r"[\w./+-]+", name) for name in headers):
            raise ValueError("expected a C++ header name")
        if not re.fullmatch(rf"{IDENT}(?:::{IDENT})*", namespace):
            raise ValueError("expected a C++ namespace")
        self.namespace = namespace
        self.aliases = aliases
        self.handles = {}
        self.rules = {}
        self.entries = set()
        self.interface = ["#pragma once", f"namespace {identifier(prefix)} {{"]
        self.source = ['#include "api.hpp"', *(f"#include <{name}>" for name in headers), SUPPORT,
                       f"namespace {prefix} {{", f"using namespace {namespace};"]
        self.declare("last_dci_error", "unsigned char*", [], [],
                     ["return reinterpret_cast<unsigned char*>(dci_error);"], returned="borrow")

    def storage(self, ty):
        identifier(ty)
        native = self.aliases.get(ty, f"std::shared_ptr<{self.namespace}::{ty}>")
        self.handles[ty] = native
        return native

    def declare(self, name, ret, params, owners, body, returned=None):
        if name in self.entries:
            raise ValueError(f"duplicate projection entry {name}")
        self.entries.add(name)
        spec = ", ".join(f"{ty} {arg}" for ty, arg in params)
        signature = f"{ret} {name}({spec}) noexcept"
        rule = {"parameters": {str(i): v for i, v in enumerate(owners) if v}}
        if returned:
            rule["return"] = returned
        if returned or rule["parameters"]:
            self.rules[f"{name}({','.join(ty for ty, _ in params)})"] = rule
        self.interface.append(signature + ";")
        self.source += [signature + " {", *("    " + line for line in body), "}", ""]

    def operation(self, name, op):
        table(op, name)
        unknown = op.keys() - {"args", "init", "fields", "before", "call", "result"}
        if unknown:
            raise ValueError(f"{name}: unexpected keys {sorted(unknown)}")
        params, owners, setup = [], [], []
        initial = table(op.get("init", {}), f"{name}.init")
        for arg, ty in arguments(op.get("args", [])):
            if arg in initial:
                raise ValueError(f"{name}: duplicate local {arg!r}")
            if ty in SCALARS:
                spelling = SCALARS[ty]
                params.append((spelling, arg))
                owners.append("borrow" if spelling.endswith("*") else None)
            else:
                optional = ty.endswith("?")
                ty = ty.removesuffix("?")
                native = self.storage(ty)
                params.append(("void*", "dci_" + arg))
                owners.append("borrow")
                ref = f"*static_cast<const {native}*>(dci_{arg})"
                if optional:
                    if ty in self.aliases:
                        raise ValueError(f"{name}: only shared objects can be optional")
                    setup.append(f"const auto {arg} = dci_{arg} ? {ref} : {native}{{}};")
                else:
                    setup += [f'if (!dci_{arg}) return dci_fail(-2, "{name}: null {arg}");',
                              f"const auto& {arg} = {ref};"]
        for local, ty in initial.items():
            native = self.aliases.get(identifier(ty), f"{self.namespace}::{ty}")
            setup.append(f"{native} {identifier(local)}{{}};")
        for field, expr in table(op.get("fields", {}), f"{name}.fields").items():
            if field.split(".")[0] not in initial or not re.fullmatch(rf"{IDENT}(?:\.{IDENT})+", field):
                raise ValueError(f"{name}: field {field!r} has no local descriptor")
            setup.append(f"{field} = {expression(expr)};")
        before = op.get("before", [])
        if not isinstance(before, list):
            raise ValueError(f"{name}.before: expected an array of expressions")
        setup.extend(f"{expression(step)};" for step in before)
        call = expression(op.get("call"))
        result = expression(op.get("result", "void"))
        if result == "void":
            setup.append(f"{call};")
        else:
            if result == "*u8":
                raise ValueError("borrowed text results require an owning native value")
            spelling = SCALARS.get(result, "void*")
            params.append((spelling + "*", "dci_out"))
            owners.append("borrow_mut")
            setup.insert(0, f'if (!dci_out) return dci_fail(-1, "{name}: missing result");')
            if result in SCALARS:
                setup.append(f"*dci_out = static_cast<{spelling}>({call});")
            else:
                native = self.storage(result)
                setup.append(f"{native} dci_value = {call};")
                if result not in self.aliases:
                    setup.append(f'if (!dci_value) return dci_fail(-4, "{name}: empty result");')
                setup.append(f"*dci_out = new {native}(std::move(dci_value));")
        body = ["try {", *("    " + line for line in setup), "    return 0;",
                "} catch (const std::exception& ex) { return dci_fail(-3, ex.what()); }",
                'catch (...) { return dci_fail(-100, "unknown C++ exception"); }']
        self.declare(name, "int", params, owners, body)

    def write(self, directory):
        for name, native in sorted(self.handles.items()):
            self.declare("release_" + name, "void", [("void*", "dci_ptr")], ["borrow_mut"],
                         [f"delete static_cast<{native}*>(dci_ptr);"])
        self.interface += ["}", "/* dci-ownership", json.dumps(self.rules, indent=2), "dci-ownership-end */", ""]
        self.source += ["}", ""]
        directory.mkdir(parents=True, exist_ok=True)
        for filename, lines in (("api.hpp", self.interface), ("instances.cpp", self.source)):
            path = directory / filename
            data = "\n".join(lines).encode()
            if not path.exists() or path.read_bytes() != data:
                path.write_bytes(data)


def build(args):
    aliases, calls = {}, {}
    for path in args.inputs:
        with open(path, "rb") as stream:
            spec = tomllib.load(stream)
        if spec.keys() - {"values", "calls"}:
            raise ValueError(f"{path}: expected [values] or [calls.*]")
        for group, output in (("values", aliases), ("calls", calls)):
            for name, value in table(spec.get(group, {}), group).items():
                if name in output or name in SCALARS:
                    raise ValueError(f"{path}: duplicate or reserved {group} entry {name!r}")
                output[identifier(name)] = expression(value) if group == "values" else value
    if not calls:
        raise ValueError("no operations selected")
    projection = Projection(args.header, args.namespace, args.prefix, aliases)
    for name, op in calls.items():
        projection.operation(name, op)
    projection.write(Path(args.output_dir))
    return 0
