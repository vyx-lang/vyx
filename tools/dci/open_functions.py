"""Materialize the closed scalar signatures selected by Vyx monomorphization."""
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


CPP_TYPES = {
    "i32": "__INT32_TYPE__", "u32": "__UINT32_TYPE__",
    "i64": "__INT64_TYPE__", "u64": "__UINT64_TYPE__",
    "f32": "float", "f64": "double", "void": "void",
}


@dataclass(frozen=True)
class Request:
    path: str
    symbol: str
    types: tuple
    params: tuple
    result: str


def read_requests(files):
    requests = {}
    for path in files:
        for number, line in enumerate(Path(path).read_text(encoding="utf8").splitlines(), 1):
            columns = line.split("\t")
            if len(columns) != 5:
                raise ValueError(f"{path}:{number}: malformed DCI request")
            name, symbol, concrete, params, result = columns
            types = tuple(concrete.split(","))
            params = tuple(params.split(",")) if params else ()
            if (not all(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", part) for part in name.split("."))
                    or not re.fullmatch(r"_Z[A-Za-z_0-9]+", symbol)
                    or result not in CPP_TYPES
                    or any(t == "void" or t not in CPP_TYPES for t in (*types, *params))):
                raise ValueError(f"{path}:{number}: invalid open DCI name or signature")
            request = Request(name, symbol, types, params, result)
            if requests.setdefault(symbol, request) != request:
                raise ValueError(f"conflicting open DCI bindings for {symbol}")
    return [requests[key] for key in sorted(requests)]


def cpp_wrapper(req):
    params = [CPP_TYPES[t] for t in req.params]
    result = CPP_TYPES[req.result]
    signature = ", ".join(f"{t} a{i}" for i, t in enumerate(params))
    args = ", ".join(f"a{i}" for i in range(len(params)))
    concrete = ", ".join(CPP_TYPES[t] for t in req.types)
    path = req.path.replace(".", "::")
    return (f'extern "C" {result} {req.symbol}({signature}) noexcept {{\n'
            f'    using Signature = {result} (*)({", ".join(params)});\n'
            f'    constexpr Signature f = static_cast<Signature>(&::{path}<{concrete}>);\n'
            f'    return f({args});\n}}\n')


def rust_wrapper(req):
    result = "()" if req.result == "void" else req.result
    signature = ", ".join(f"a{i}: {t}" for i, t in enumerate(req.params))
    args = ", ".join(f"a{i}" for i in range(len(req.params)))
    path = req.path.replace(".", "::")
    return (f'#[unsafe(no_mangle)]\npub extern "C" fn {req.symbol}({signature}) -> {result} {{\n'
            f'    let f: fn({", ".join(req.params)}) -> {result} = '
            f'producer::{path}::<{", ".join(req.types)}>;\n    f({args})\n}}\n')


def materialize(args):
    requests = read_requests(args.requests)
    provider = Path(args.provider).resolve(strict=True)
    output = Path(args.output).resolve()
    if output in {provider, *(Path(p).resolve() for p in args.requests)}:
        raise ValueError("output would overwrite an input")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        work = Path(folder)
        artifact = work / "artifact"
        if args.lang == "cpp":
            source = work / "bridge.cpp"
            source.write_text("".join(map(cpp_wrapper, requests)), encoding="utf8")
            command = [args.compiler, "-std=c++20", "--target=" + args.target,
                       *args.compiler_arg, "-include", str(provider), "-c", str(source), "-o", str(artifact)]
        else:
            lib = work / "libproducer.rlib"
            compiler = [args.compiler, "--edition=2021", "--target", args.target, "-Cpanic=abort", *args.compiler_arg]
            subprocess.run([*compiler, "--crate-name", "vyx_dci_producer", "--crate-type=rlib",
                            str(provider), "-o", str(lib)], check=True)
            source = work / "bridge.rs"
            source.write_text("".join(map(rust_wrapper, requests)), encoding="utf8")
            command = [*compiler, "--crate-name", "vyx_dci_bridge", "--crate-type=staticlib",
                       "--print=native-static-libs", "--extern", "producer=" + str(lib), str(source), "-o", str(artifact)]
        subprocess.run(command, check=True)
        artifact.replace(output)
    return 0
