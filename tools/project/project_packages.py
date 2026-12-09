"""Load the declared package graph and bind dependency aliases to project targets."""
from dataclasses import asdict, dataclass, replace
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib

# SemVer 2.0. Numeric prerelease identifiers cannot have leading zeroes.
NUMBER = r"(?:0|[1-9][0-9]*)"
PRERELEASE = rf"(?:{NUMBER}|[0-9]*[A-Za-z-][A-Za-z0-9-]*)"
VERSION = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:-{PRERELEASE}(?:\.{PRERELEASE})*)?(?:\+[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)?")


def version(value):
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        raise ValueError(f"expected an exact semantic version, got {value!r}")
    return value


@dataclass
class Package:
    manifest: Path
    metadata: dict
    targets: dict
    dependencies: dict
    build_dependencies: dict
    scripts: dict
    hooks: dict
    platforms: dict

    @property
    def root(self):
        return self.manifest.parent

    @property
    def name(self):
        return self.metadata["name"]


def git_source(cache, root, spec):
    url, rev = spec["git"], spec["rev"]
    if not re.fullmatch(r"[a-fA-F0-9]{40}", rev):
        raise ValueError("Git dependency rev must be a full 40-character commit SHA")
    if "://" not in url and not re.match(r"^[^/@]+@[^/:]+:", url):
        url = str((root / url).resolve())
    key = hashlib.sha256(json.dumps([url, rev.lower()]).encode()).hexdigest()
    checkout = cache / key
    if not checkout.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            staging = Path(temp) / "source"
            subprocess.run(["git", "init", "--quiet", staging], check=True)
            git = ["git", "-C", staging]
            subprocess.run([*git, "fetch", "--quiet", "--depth=1", "--", url, rev], check=True)
            subprocess.run([*git, "checkout", "--quiet", "--detach", rev], check=True)
            staging.rename(checkout)
    actual = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
    if actual != rev.lower():
        raise ValueError(f"Git checkout does not match pinned revision {rev}")
    if subprocess.run(["git", "-C", checkout, "diff", "--quiet", "HEAD", "--"]).returncode:
        raise ValueError(f"tracked Git dependency files differ from pinned revision {rev} in {checkout}")
    return checkout


class Packages:
    def __init__(self, manifest, load):
        self.by_path = {}
        self.by_name = {}
        self.edges = {}
        self.order = []
        self.cache = manifest.parent / ".vyx" / "packages"
        self.root = self._load(manifest, load, [])

    def _load(self, path, load, stack):
        path = path.resolve(strict=True)
        if path in stack:
            raise ValueError("package dependency cycle: " + " -> ".join(str(p) for p in [*stack, path]))
        if path in self.by_path:
            return self.by_path[path]
        pkg = load(path)
        if pkg.name in self.by_name:
            raise ValueError(f"package {pkg.name} resolves to conflicting sources: {self.by_name[pkg.name]} and {path}")
        self.by_name[pkg.name] = path
        self.by_path[path] = pkg
        for scope, entries in (("dependencies", pkg.dependencies), ("build-dependencies", pkg.build_dependencies)):
            for alias, spec in entries.items():
                folder = git_source(self.cache, pkg.root, spec) if "git" in spec else pkg.root / spec["path"]
                dep = self._load(folder / "Vyx.toml" if folder.is_dir() else folder, load, [*stack, path])
                if "version" in spec and spec["version"] != dep.metadata.get("version"):
                    raise ValueError(f"{pkg.name}.{alias} requires {spec['version']}, found {dep.metadata.get('version')}")
                target = spec.get("target", dep.metadata.get("default"))
                if target is None and len(dep.targets) == 1:
                    target = next(iter(dep.targets))
                if target not in dep.targets:
                    raise ValueError(f"select an existing target for dependency {pkg.name}.{alias}")
                self.edges[path, scope, alias] = (dep, target)
        self.order.append(pkg)
        return pkg

    def lock(self, locked, write):
        rows = ["format = 1"]
        for (path, scope, alias), (dep, target) in sorted(self.edges.items(), key=lambda e: (self.by_path[e[0][0]].name, *e[0][1:])):
            pkg = self.by_path[path]
            entries = pkg.dependencies if scope == "dependencies" else pkg.build_dependencies
            row = dict(owner=pkg.name, scope=scope, alias=alias, package=dep.name, target=target,
                       version=dep.metadata.get("version", ""))
            row.update({k: v for k, v in entries[alias].items() if k in ("path", "git", "rev")})
            rows.extend(["", "[[dependency]]", *(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in sorted(row.items()))])
        path = self.root.root / "Vyx.lock"
        if self.edges or path.exists():
            contents = ("\n".join(rows) + "\n").encode()
            if locked:
                if not path.exists() or tomllib.loads(path.read_text(encoding="utf-8")) != tomllib.loads(contents.decode()):
                    raise ValueError("Vyx.lock is missing or out of date for --locked")
            else:
                write(path, contents)

    def graph(self, pkg, roots, script=None):
        targets, owners = {}, {}
        def ref(owner, key, for_script):
            if key in owner.targets:
                return owner, key
            for scope in (("build-dependencies", "dependencies") if for_script else ("dependencies",)):
                edge = self.edges.get((owner.manifest, scope, key))
                if edge:
                    return edge
            if key in owner.build_dependencies:
                raise ValueError(f"{key} is a build dependency; use it from a build script")
            raise ValueError(f"unknown target: {key} (package {owner.name})")

        def visit(owner, local, original, for_script=False):
            key = local if owner is pkg else f"pkg.{owner.name}.{local}"
            if key in targets:
                if owners[key] is not owner:
                    raise ValueError(f"dependency target name collision: {key}")
                return key
            owners[key] = owner
            target = replace(original, deps=[], libraries=[str(owner.root / p) for p in original.libraries])
            targets[key] = target
            for dep_key in original.deps:
                dep, name = ref(owner, dep_key, for_script)
                target.deps.append(visit(dep, name, dep.targets[name], for_script and dep is owner))
            return key

        if script and "program" in script:
            key = "__script_" + script["name"]
            if key in pkg.targets:
                raise ValueError(f"build script target name collision: {key}")
            resolved = [visit(pkg, key, script["program"], True)]
        elif script:
            owner, key = ref(pkg, script["target"], True)
            resolved = [visit(owner, key, owner.targets[key], True)]
        else:
            resolved = []
            for key in roots:
                if key not in pkg.targets:
                    raise ValueError(f"unknown target: {key} (package {pkg.name})")
                resolved.append(visit(pkg, key, pkg.targets[key]))
        return targets, owners, resolved

    def metadata(self):
        return {"root": self.root.name, "packages": [
            {**p.metadata, "manifest": str(p.manifest), "targets": {k: asdict(t) for k, t in p.targets.items()},
             "dependencies": p.dependencies, "build-dependencies": p.build_dependencies, "hooks": p.hooks,
             "platforms": p.platforms,
             "scripts": {k: {key: asdict(v) if key == "program" else v for key, v in s.items()}
                         for k, s in p.scripts.items()}} for p in self.order]}
