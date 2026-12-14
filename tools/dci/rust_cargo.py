"""Replay the compiler environment selected by Cargo, without reconstructing it.

Cargo owns dependency resolution, feature/cfg selection, proc macros, build
scripts and OUT_DIR.  A small native rustc wrapper records actual target library
invocations so probes and output tracking can reuse their arguments and environment.
No library names, feature lists or dependency search paths are guessed here.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
from dataclasses import dataclass
from graphlib import TopologicalSorter
from pathlib import Path
import subprocess
import tempfile
import shutil
from typing import Sequence


class CargoError(RuntimeError):
    pass


@dataclass(frozen=True)
class OutputDependency:
    package_id: str
    crate_name: str
    library: Path
    ir: Path


def _runtime_graph(metadata, root):
    """Follow normal edges only. Keep Cargo IDs distinct across renames and versions."""
    nodes = {node["id"]: node for node in metadata["resolve"]["nodes"]}
    graph = {}
    pending = [root]
    while pending:
        current = pending.pop()
        if current in graph:
            continue
        graph[current] = set()
        for dep in nodes[current]["deps"]:
            if any(kind["kind"] in (None, "normal") for kind in dep["dep_kinds"]):
                graph[current].add(dep["pkg"])
                pending.append(dep["pkg"])
    del graph[root]
    return graph


class CargoRustcArgs(list[str]):
    def __init__(self, args: Sequence[str], environment: dict[str, str]):
        super().__init__(args)
        self.environment = environment


_WRAPPER = r'''
use std::{env, fs, process::{Command, exit}};
fn quote(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""), '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"), '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"), c if c < ' ' => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"'); out
}
fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let selected = env::var("VYX_DCI_CAPTURE_CRATE").unwrap();
    let target = env::var("VYX_DCI_CAPTURE_TARGET").unwrap();
    let target_lib = args.windows(2).any(|a| a[0] == "--target" && a[1] == target)
        && args.windows(2).any(|a| a[0] == "--crate-type" && matches!(a[1].as_str(), "lib" | "rlib"));
    let matches = target_lib && args.windows(2).any(|a| a[0] == "--crate-name" && a[1] == selected)
        && env::var_os("CARGO_MANIFEST_DIR") == env::var_os("VYX_DCI_CAPTURE_DIR");
    if matches || (target_lib && env::var_os("VYX_DCI_CAPTURE_LIBS").is_some()) {
        let mut capture = std::path::PathBuf::from(env::var_os("VYX_DCI_CAPTURE_FILE").unwrap());
        if !matches {
            // Cargo's per-unit suffix distinguishes versions and feature sets.
            let name = args.windows(2).find(|a| a[0] == "--crate-name").unwrap();
            let suffix = args.iter().find_map(|a| a.strip_prefix("extra-filename=")).unwrap_or("");
            capture.set_file_name(format!("{}{}.json", name[1], suffix));
        }
        let arguments = args.iter().skip(1).map(|a| quote(a)).collect::<Vec<_>>().join(",");
        let environment = env::vars().map(|(k, v)| format!("{}:{}", quote(&k), quote(&v))).collect::<Vec<_>>().join(",");
        let data = format!("{{\"rustc\":{},\"arguments\":[{}],\"environment\":{{{}}},\"cwd\":{}}}", quote(&args[0]), arguments, environment, quote(&env::current_dir().unwrap().to_string_lossy()));
        fs::write(capture, data).unwrap();
    }
    let mut command = Command::new(&args[0]);
    command.args(&args[1..]);
    if !matches && target_lib && env::var_os("VYX_DCI_PROJECT_IR").is_some() {
        // In project builds Cargo caches this pair as one unit. Keeping
        // pre-inlining IR avoids replaying unchanged dependency invocations.
        command.args(["--emit=llvm-ir", "-Copt-level=0", "-Ccodegen-units=1",
                      "-Cno-prepopulate-passes", "-Cdebuginfo=0", "-Cpanic=unwind"]);
    }
    let status = command.status().unwrap();
    exit(status.code().unwrap_or(1));
}
'''


def _run(command: list[str], *, environment: dict[str, str] | None = None,
         cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, env=environment, cwd=cwd, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=600)
    if result.returncode:
        raise CargoError(f"Cargo producer command failed ({result.returncode}):\n"
                         f"{result.stderr.strip() or result.stdout.strip()}")
    return result


class CargoContext:
    """A selected Cargo library plus its complete measured compile environment."""

    def __init__(self, manifest: Path, *, package: str | None, rustc: str,
                 target: str, features: Sequence[str] = (),
                 no_default_features: bool = False, offline: bool = False,
                 locked: bool = False, work_root: Path | None = None,
                 project_target: Path | None = None):
        self.manifest = Path(manifest).resolve()
        if not self.manifest.is_file():
            raise CargoError(f"Cargo manifest not found: {self.manifest}")
        self._temp = None
        if work_root is None:
            self._temp = tempfile.TemporaryDirectory(prefix="vyx-dci-cargo-")
            self.work = Path(self._temp.name)
        else:
            self.work = Path(work_root).resolve()
            self.work.mkdir(parents=True, exist_ok=True)
        options = ["--manifest-path", str(self.manifest)]
        if offline:
            options.append("--offline")
        if locked:
            options.append("--locked")
        if features:
            options.extend(["--features", ",".join(features)])
        if no_default_features:
            options.append("--no-default-features")
        environment = dict(os.environ, RUSTC=rustc)
        metadata = json.loads(_run(["cargo", "metadata", "--format-version", "1", "--filter-platform", target,
                                    *options], environment=environment, cwd=self.manifest.parent).stdout)
        if package:
            selected = [p for p in metadata["packages"]
                        if p["name"] == package or p["id"] == package]
        else:
            selected = [p for p in metadata["packages"]
                        if Path(p["manifest_path"]).resolve() == self.manifest]
        if len(selected) != 1:
            raise CargoError(f"Cargo package selection {package!r} is ambiguous or absent; "
                             "select its exact package ID with --package")
        self.package = selected[0]
        targets = [t for t in self.package["targets"] if {"lib", "rlib"}.intersection(t["kind"])]
        if len(targets) != 1:
            raise CargoError("selected Cargo package must have exactly one library target")
        self.root = Path(targets[0]["src_path"]).resolve()
        self.crate_name = targets[0]["name"].replace("-", "_")
        self.edition = str(self.package["edition"])
        self.target = target
        self.project_build = project_target is not None
        self.target_dir = project_target.resolve() if self.project_build else self.work / "target"
        self.workspace = Path(metadata["workspace_root"])
        self.package_dirs = {p["id"]: Path(p["manifest_path"]).parent for p in metadata["packages"]}
        if self.project_build:
            self.input_state = self.target_dir / "vyx-sources.json"
            self._refresh_backdated_inputs(environment, offline, locked)
        self.runtime_graph = _runtime_graph(metadata, self.package["id"])
        wrapper_source = self.work / "capture.rs"
        wrapper_source.write_text(_WRAPPER, encoding="utf-8")
        wrapper = self.work / ("capture.exe" if os.name == "nt" else "capture")
        _run([rustc, "--edition", "2021", str(wrapper_source), "-o", str(wrapper)])
        environment.update(RUSTC_WRAPPER=str(wrapper),
                           VYX_DCI_CAPTURE_CRATE=self.crate_name,
                           VYX_DCI_CAPTURE_DIR=str(Path(self.package["manifest_path"]).parent),
                           VYX_DCI_CAPTURE_TARGET=target)
        emit = "--emit=llvm-ir,metadata,link"
        if self.project_build:
            environment.update(VYX_DCI_PROJECT_IR="1", CARGO_INCREMENTAL="0")
            # Root probes need the current configuration and environment
            # even when Cargo reuses all dependencies and build scripts.
            emit = f"--emit=metadata,link,llvm-ir={self.work / 'provider.ll'}"
        elif self._temp and self.runtime_graph:
            environment.update(VYX_DCI_CAPTURE_LIBS="1", CARGO_INCREMENTAL="0")
        capture = self.work / "invocation.json"
        environment["VYX_DCI_CAPTURE_FILE"] = str(capture)
        result = _run(["cargo", "rustc", *options, "--package", self.package["id"], "--lib",
                       "--target", target, "--target-dir", str(self.target_dir),
                       "--message-format=json-render-diagnostics", "--", emit],
                      environment=environment, cwd=self.manifest.parent)
        if not capture.is_file():
            raise CargoError("Cargo did not invoke the selected package's rustc")
        invocation = self._invocation(capture)
        self.environment = invocation["environment"]
        self.args = CargoRustcArgs(self._replay_arguments(invocation["arguments"]), self.environment)
        messages = list(map(json.loads, result.stdout.splitlines()))
        artifacts = [msg for msg in messages
                     if msg["reason"] == "compiler-artifact"]
        self.libraries = self._runtime_libraries(artifacts)
        self.build_messages = messages
        self.provenance = {
            "manifest_path": str(self.manifest), "package_id": self.package["id"],
            "name": self.package["name"], "version": self.package["version"],
            "source": self.package.get("source"),
            "features": next((unit["features"] for unit in artifacts
                              if unit["package_id"] == self.package["id"]
                              and unit["target"]["name"] == self.crate_name), []),
            "packages": [{"id": p["id"], "source": p.get("source"),
                          "manifest_sha256": _digest(Path(p["manifest_path"]))}
                         for p in metadata["packages"]],
            "lock_sha256": _digest(Path(metadata["workspace_root"]) / "Cargo.lock"),
        }

    @staticmethod
    def _invocation(capture: Path):
        invocation = json.loads(capture.read_text(encoding="utf-8"))
        for name in ("RUSTC_WRAPPER", "VYX_DCI_CAPTURE_CRATE", "VYX_DCI_CAPTURE_FILE",
                     "VYX_DCI_CAPTURE_DIR", "VYX_DCI_CAPTURE_TARGET", "VYX_DCI_CAPTURE_LIBS",
                     "VYX_DCI_PROJECT_IR", "CARGO_MAKEFLAGS", "MAKEFLAGS", "MFLAGS"):
            invocation["environment"].pop(name, None)
        return invocation

    def _refresh_backdated_inputs(self, environment, offline, locked):
        """Cargo normally compares mtimes. A restored file may have older
        timestamps despite a content change detected by the project driver.
        Invalidate just the affected packages in the private target tree."""
        if not self.input_state.is_file():
            return
        checked = self.input_state.stat().st_mtime_ns
        state = json.loads(self.input_state.read_text(encoding="utf8"))
        owners = {directory.resolve(): key for key, directory in self.package_dirs.items()}
        dirty = set()
        for filename, previous in state["sources"].items():
            path = Path(filename)
            if path.is_file() and path.stat().st_mtime_ns <= checked and _digest(path) != previous:
                owner = next((owners[parent] for parent in path.parents if parent in owners), None)
                if owner:
                    dirty.add(owner)
        for package, ir in state["ir"].items():
            if package in self.package_dirs and not Path(ir).is_file():
                dirty.add(package)
        if dirty:
            args = ["cargo", "clean", "--manifest-path", str(self.manifest),
                    "--target-dir", str(self.target_dir), "--target", self.target]
            if offline:
                args.append("--offline")
            if locked:
                args.append("--locked")
            for package in sorted(dirty):
                args.extend(["-p", package])
            _run(args, environment=environment, cwd=self.manifest.parent)

    def write_build_info(self, destination, stderr, *, bitcode=""):
        """Publish link requirements and build inputs separately from the ABI."""
        if not destination:
            return
        line = next((line.split("native-static-libs:", 1)[1] for line in stderr.splitlines()
                     if "native-static-libs:" in line), None)
        if line is None:
            raise CargoError("rustc did not report native-static-libs")
        inputs = {self.manifest, self.workspace / "Cargo.lock", self.workspace / "Cargo.toml"}
        variables = set()
        for directory in self.manifest.parents:
            inputs.update(directory / name for name in (".cargo/config", ".cargo/config.toml",
                                                         "rust-toolchain", "rust-toolchain.toml"))
        home = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
        inputs.update([home / "config", home / "config.toml"])
        for message in self.build_messages:
            package = self.package_dirs.get(message.get("package_id"))
            if not package:
                continue
            inputs.add(package / "Cargo.toml")
            if message["reason"] == "compiler-artifact":
                inputs.add(Path(message["target"]["src_path"]))
            if message["reason"] != "build-script-executed":
                continue
            output = Path(message["out_dir"]).parent / "output"
            watched = False
            for row in output.read_text(encoding="utf8", errors="replace").splitlines():
                directive = re.match(r"cargo::?rerun-if-(env-)?changed=(.+)", row)
                if directive:
                    watched = True
                    if directive[1]:
                        variables.add(directive[2])
                    else:
                        inputs.add(package / directive[2])
            if not watched:
                inputs.add(package)
        # rustc's dep-info contains module parts, include! / include_bytes!
        # inputs, and the names of variables read by env! and option_env!.
        for depfile in self.target_dir.rglob("*.d"):
            for row in depfile.read_text(encoding="utf8", errors="replace").splitlines():
                if row.startswith("# env-dep:"):
                    variable = row[10:].split("=", 1)[0]
                    if re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", variable):
                        variables.add(variable)
                elif row.endswith(":") and ": " not in row:
                    path = Path(row[:-1].replace("\\ ", " "))
                    if path.is_absolute():
                        inputs.add(path)
                    else:
                        inputs.add(self.workspace / path)
                        for directory in self.package_dirs.values():
                            if (directory / path).is_file():
                                inputs.add(directory / path)
        data = dict(libraries=shlex.split(line), bitcode=bitcode, environment=sorted(variables),
                    inputs=sorted({p.resolve().as_posix() for p in inputs
                                   if not p.resolve().is_relative_to(self.work)
                                   and not p.resolve().is_relative_to(self.target_dir)}))
        state = dict(sources={path: _digest(Path(path)) for path in data["inputs"] if Path(path).is_file()},
                     ir={unit.package_id: str(unit.ir) for unit in self.libraries})
        pending = self.input_state.with_suffix(".tmp")
        pending.write_text(json.dumps(state), encoding="utf8")
        pending.replace(self.input_state)
        Path(destination).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")

    @property
    def externs(self) -> dict[str, Path]:
        # Use rustc's local names, which can differ from both package and lib names.
        result = {}
        for flag, value in zip(self.args, self.args[1:]):
            if flag == "--extern" and value.endswith(".rlib") and "=" in value:
                alias, path = value.split("=", 1)
                result[alias] = Path(path)
        return result

    def _runtime_libraries(self, artifacts) -> list[OutputDependency]:
        """Intersect the resolved graph with target artifacts from this Cargo invocation."""
        units = {}
        for artifact in artifacts:
            package_id = artifact["package_id"]
            if package_id not in self.runtime_graph:
                continue
            for filename in artifact["filenames"]:
                library = Path(filename).resolve()
                if library.suffix != ".rlib" or not library.is_relative_to(self.target_dir / self.target):
                    continue
                ir = library.with_name(library.stem.removeprefix("lib") + ".ll")
                units.setdefault(package_id, []).append(OutputDependency(
                    package_id, artifact["target"]["name"], library, ir))
        return [unit for package_id in TopologicalSorter(self.runtime_graph).static_order()
                for unit in units.get(package_id, ())]

    def output_dependencies(self) -> list[OutputDependency]:
        """Replay target rustc units in dependency order in our private build.
        Cargo has already executed build scripts and selected cfgs and OUT_DIR.
        Do not run them again or change the producer's own target directory.
        """
        for unit in self.libraries:
            if self.project_build:
                if not unit.ir.is_file():
                    raise CargoError(f"missing Cargo output IR for {unit.package_id} in {self.target_dir}")
                continue
            capture = self.work / (unit.ir.stem + ".json")
            if not capture.is_file():
                raise CargoError(f"missing Cargo rustc invocation for {unit.package_id}")
            invocation = self._invocation(capture)
            _run([invocation["rustc"], *invocation["arguments"], "--emit=llvm-ir", "-Copt-level=0",
                  "-Ccodegen-units=1", "-Cno-prepopulate-passes", "-Cdebuginfo=0", "-Cpanic=unwind"],
                 environment=invocation["environment"], cwd=Path(invocation["cwd"]))
            if not unit.ir.is_file():
                raise CargoError(f"Cargo did not produce matching LLVM IR for {unit.package_id}")
        return self.libraries

    def declarations(self, rustc: str, target: str):
        """Ask the pinned compiler for expanded syntax and reachable public APIs.

        Rust's JSON documentation and expanded syntax are versioned producer
        interfaces.  RUSTC_BOOTSTRAP enables those interfaces on the selected
        toolchain; changing or lacking them is a hard error, never a fallback to
        unexpanded macro/feature guesses.
        """
        environment = dict(self.environment, RUSTC_BOOTSTRAP="1")
        expanded = _run([rustc, str(self.root), "--crate-name", self.crate_name,
                         "--crate-type", "lib", "--edition", self.edition,
                         "--target", target, "-Z", "unpretty=expanded", *self.args],
                        environment=environment, cwd=self.root.parent).stdout
        path = self.work / "expanded.rs"
        path.write_text(expanded, encoding="utf-8")
        rustdoc = shutil.which("rustdoc")
        if rustdoc is None:
            raise CargoError("selected Rust toolchain has no rustdoc JSON authority")
        docdir = self.work / "rustdoc"
        docdir.mkdir(exist_ok=True)
        _run([rustdoc, str(self.root), "--crate-name", self.crate_name,
              "--edition", self.edition, "--target", target,
              "--output-format", "json", "-Z", "unstable-options",
              "--document-private-items", "-o", str(docdir), *self.args],
             environment=environment, cwd=self.root.parent)
        docfile = docdir / (self.crate_name + ".json")
        if not docfile.is_file():
            raise CargoError("rustdoc did not publish the selected package's public API document")
        document = json.loads(docfile.read_text(encoding="utf-8"))
        if not isinstance(document.get("index"), dict) or document.get("root") is None:
            raise CargoError("selected rustdoc JSON format is unsupported")
        self.provenance["rustdoc_format_version"] = document.get("format_version")
        return path, self._public_exports(document)

    @staticmethod
    def _public_exports(document) -> dict[tuple[str, ...], tuple[str, ...]]:
        index = document["index"]
        paths = document.get("paths", {})
        public = {}
        visited = set()
        def canonical(identifier, fallback):
            path = paths.get(str(identifier), {}).get("path")
            return tuple(path[1:]) if path else fallback
        def walk(identifier, exposed, *, reexport=False):
            item = index.get(str(identifier))
            if not item or (identifier, exposed) in visited:
                return
            visited.add((identifier, exposed))
            if not reexport and item.get("visibility") != "public":
                return
            inner = item.get("inner", {})
            kind = next(iter(inner), "")
            content = inner.get(kind) or {}
            if kind == "use":
                target = content.get("id")
                if target is None:
                    return
                if content.get("is_glob"):
                    source = index.get(str(target), {}).get("inner", {}).get("module", {})
                    for child in source.get("items", []):
                        child_item = index.get(str(child), {})
                        if child_item.get("name"):
                            walk(child, exposed[:-1] + (child_item["name"],))
                else:
                    walk(target, exposed, reexport=True)
                return
            if kind == "module":
                for child in content.get("items", []):
                    child_item = index.get(str(child), {})
                    name = child_item.get("name")
                    if name:
                        walk(child, exposed + (name,))
                return
            if kind in {"function", "struct", "enum", "type_alias", "trait"}:
                owner = canonical(identifier, exposed)
                public[exposed] = owner
                if kind in {"struct", "enum"}:
                    for implementation in content.get("impls", []):
                        declaration = index.get(str(implementation), {}).get("inner", {}).get("impl", {})
                        if declaration.get("trait") is not None:
                            continue
                        for method in declaration.get("items", []):
                            method_item = index.get(str(method), {})
                            if method_item.get("visibility") == "public" and "function" in method_item.get("inner", {}):
                                name = method_item["name"]
                                public[exposed + (name,)] = owner + (name,)
        root = index[str(document["root"])]["inner"]["module"]
        for item in root.get("items", []):
            name = index.get(str(item), {}).get("name")
            if name:
                walk(item, (name,))
        return public

    def _replay_arguments(self, arguments: list[str]) -> list[str]:
        replaced = {"--crate-name", "--crate-type", "--edition", "--emit", "--out-dir",
                    "--target", "--error-format", "--json", "--color"}
        result: list[str] = []
        index = 0
        while index < len(arguments):
            value = arguments[index]
            if value in replaced:
                index += 2
                continue
            if any(value.startswith(option + "=") for option in replaced):
                index += 1
                continue
            if value == "-C" and index + 1 < len(arguments):
                codegen = arguments[index + 1]
                if codegen.startswith(("incremental=", "extra-filename=")):
                    index += 2
                    continue
            if value == "--extern" and index + 1 < len(arguments):
                specification = arguments[index + 1]
                if "=" in specification:
                    name, filename = specification.split("=", 1)
                    metadata = Path(filename)
                    library = metadata.with_suffix(".rlib")
                    # Cargo passes rmeta to rustc for checking, even when it
                    # also emitted the same dependency's rlib.  A native
                    # materialization needs that measured sibling artifact.
                    if metadata.suffix == ".rmeta" and library.is_file():
                        specification = name + "=" + str(library)
                result.extend([value, specification])
                index += 2
                continue
            if not value.startswith("-") and value.endswith(".rs"):
                index += 1
                continue
            result.append(value)
            index += 1
        return result

    def close(self) -> None:
        if self._temp is not None:
            self._temp.cleanup()


def _digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
