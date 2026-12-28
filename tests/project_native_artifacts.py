"""Real native artifact manifest/export, SHA-256 boundaries and rejection paths."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def verify(args, root):
    repo = Path(__file__).resolve().parents[1]
    env = dict(os.environ, VYX_PROJECT_ENGINE="native",
               VYX_CLANG=str(args.clang),
               VYX_CMAKE=str(root / "nonexistent cmake"),
               VYX_NINJA=str(root / "nonexistent ninja"))
    env.setdefault("VYX_STDLIB", str(repo / "stdlib"))
    host = subprocess.check_output([str(args.clang), "-print-target-triple"],
                                   env=env, text=True).strip()
    config = '''[project]
name = "native_artifacts"
default = "app"
[targets.app]
kind = "exe"
sources = ["app.vyx"]
deps = ["provider"]
[targets.provider]
kind = "shared"
sources = ["provider.vyx"]
[targets.probe]
kind = "object"
sources = ["probe.vyx"]
[targets.lib]
kind = "static"
sources = ["lib.c"]
[targets.parallel_app]
kind = "exe"
sources = ["parallel.vyx"]
deps = ["tasks", "sync"]
[dependencies]
tasks = "std:tasks"
sync = "std:sync"
'''
    (root / "app.vyx").write_text("module app; use provider; fn main()->i32{return answer();}\n")
    (root / "provider.vyx").write_text("module provider; pub fn answer()->i32{return 42;}\n")
    (root / "probe.vyx").write_text("module probe; pub fn answer()->i32{return 42;}\n")
    (root / "lib.c").write_text("int answer(void){return 42;}\n")
    (root / "parallel.vyx").write_text("module parallel_app; use std.tasks; use std.sync; parallel async fn answer()->i32 {await delay(1);return 42;} fn main()->i32{return await answer();}\n")

    # NIST padding boundaries, plus the streaming read-buffer edges.
    sizes = [0, 1, 55, 56, 63, 64, 65, 65535, 65536, 65537, 131105]
    for i, size in enumerate(sizes):
        name = f"blob_{i}"
        config += f'\n[targets.{name}]\nkind="prebuilt"\nartifact="{name}.bin"\n'
        (root / (name + ".bin")).write_bytes(bytes(range(256)) * (size // 256) + bytes(range(size % 256)))
    manifest = root / "Vyx.toml"
    manifest.write_text(config, encoding="utf-8")

    def build(*flags, ok=True):
        result = subprocess.run([str(args.compiler), "build", "--verbose", "-j2", *map(str, flags)],
                                cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=240)
        assert (result.returncode == 0) == ok, (flags, result.returncode, result.stdout)
        if ok:
            assert "project backend=native" in result.stdout, result.stdout
            assert "CMake Error" not in result.stdout, result.stdout
        return result.stdout

    def receipt(path, selected, export=None):
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        assert doc["schema"] == 1 and doc["project"] == "native_artifacts" and doc["host"] == host, doc
        rows = {(x["target"], x["requested_triplet"]): x for x in doc["artifacts"]}
        assert set(rows) == {(x, host) for x in selected} and len(rows) == len(doc["artifacts"]), rows
        for key, row in rows.items():
            assert row["triplet"] == host and row["system"] and row["kind"], row
            assert Path(row["toolchain"]["clang"]).is_file(), row
            assert [f["path"] for f in row["files"] if f["role"] == "primary"] == [row["primary"]], row
            for f in row["files"]:
                path = Path(f["path"])
                data = path.read_bytes()
                assert len(data) == f["size"] and hashlib.sha256(data).hexdigest() == f["sha256"], f
                if export is not None:
                    relative = f.get("relative_path", path.name)
                    assert path.resolve() == (export / key[1] / key[0] / relative).resolve(), f
                    assert Path(f["build_path"]).read_bytes() == data, f
                else:
                    assert "build_path" not in f, f
        return rows

    report = root / "receipt.json"
    exported = root / "export with spaces"
    targets = ["app", "probe", "lib", *[f"blob_{i}" for i in range(len(sizes))]]
    options = [arg for target in targets for arg in ("--target", target)]
    build(*options, "--artifact-manifest", report, "--output-dir", exported)
    rows = receipt(report, targets, exported)
    app = Path(rows["app", host]["primary"])
    assert subprocess.run([app], cwd=app.parent, env=env).returncode == 42
    assert any(f["role"] == "shared-dependency" for f in rows["app", host]["files"])
    assert Path(rows["lib", host]["primary"]).read_bytes().startswith(b"!<arch>\n")
    for i, size in enumerate(sizes):
        entry = rows[f"blob_{i}", host]["files"][0]
        assert entry["size"] == size
    report_bytes = report.read_bytes()
    before = {Path(f["path"]): Path(f["path"]).stat().st_mtime_ns
              for row in rows.values() for f in row["files"]}
    build(*options, "--artifact-manifest", report, "--output-dir", exported)
    assert report.read_bytes() == report_bytes
    assert all(p.stat().st_mtime_ns == t for p, t in before.items())

    # No output-dir: build paths and checksums still appear, with no fake copy path.
    direct = root / "direct.json"
    build("--target", "app", "--artifact-manifest", direct)
    direct_rows = receipt(direct, ["app"])
    source = root / "app.vyx"
    old_source = source.read_bytes()
    message = build("--target", "app", "--artifact-manifest", source, ok=False)
    assert "overwrite" in message.lower() and source.read_bytes() == old_source, message
    product = Path(direct_rows["app", host]["primary"])
    old_product = product.read_bytes()
    message = build("--target", "app", "--artifact-manifest", product, ok=False)
    assert "overwrite" in message.lower() and product.read_bytes() == old_product, message
    message = build("--target", "app", "--artifact-manifest", app, "--output-dir", exported, ok=False)
    assert "overwrite" in message.lower() and report.read_bytes() == report_bytes, message

    # A preexisting export link must not redirect even a single file.
    outside = root / "outside"
    outside.mkdir()
    linked = root / "linked export"
    try:
        linked.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        linked = None
    if linked:
        message = build("--target", "app", "--artifact-manifest", report, "--output-dir", linked, ok=False)
        assert "link" in message.lower() and not list(outside.iterdir()) and report.read_bytes() == report_bytes, message
        # The same guard must be used for the subsequently written receipt.
        message = build("--target", "app", "--artifact-file", linked / "product.txt", ok=False)
        assert "link" in message.lower() and not list(outside.iterdir()), message
        message = build("--target", "app", "--artifact-manifest", linked / "report.json", ok=False)
        assert "link" in message.lower() and not list(outside.iterdir()), message

    # A real Darwin system-root alias is not a user-created export link.
    # The original /var spelling is what Python tempfile returns on CI.
    # Exercise that spelling and /tmp explicitly; all descendants still
    # use the original no-link and no-overwrite protections.
    if sys.platform == "darwin":
        def system_alias_roundtrip(physical, logical):
            assert physical.resolve() == logical.resolve() and physical != logical
            alias_report = logical / "alias-report.json"
            alias_receipt = logical / "alias-product.txt"
            alias_output = logical / "alias-output"
            build("--target", "app", "--artifact-manifest", alias_report,
                  "--artifact-file", alias_receipt, "--output-dir", alias_output)
            alias_rows = receipt(alias_report, ["app"], alias_output)
            primary = Path(alias_rows["app", host]["primary"])
            assert primary == physical / "alias-output" / host / "app" / primary.name
            assert Path(alias_receipt.read_text(encoding="utf-8").strip()) == primary
            assert subprocess.run([primary], cwd=primary.parent, env=env).returncode == 42
            old_report = alias_report.read_bytes()
            target = physical / "untrusted-destination"
            target.mkdir()
            (physical / "untrusted-link").symlink_to(target, target_is_directory=True)
            message = build("--target", "app", "--artifact-manifest", alias_report,
                            "--output-dir", logical / "untrusted-link", ok=False)
            assert "link" in message.lower() and not list(target.iterdir())
            message = build("--target", "app", "--artifact-file", logical / "untrusted-link" / "x", ok=False)
            assert "link" in message.lower() and not list(target.iterdir())
            assert alias_report.read_bytes() == old_report

        private_var = Path("/private/var")
        if root.is_relative_to(private_var):
            alias_root = Path("/var") / root.relative_to(private_var)
            system_alias_roundtrip(root, alias_root)
            message = build("--target", "app", "--artifact-file", alias_root / "app.vyx", ok=False)
            assert "overwrite" in message.lower() and source.read_bytes() == old_source
        with tempfile.TemporaryDirectory(prefix="vyx-darwin-alias-", dir="/tmp") as tmp:
            logical = Path(tmp)
            physical = logical.resolve()
            assert logical.is_relative_to("/tmp") and physical.is_relative_to("/private/tmp")
            system_alias_roundtrip(physical, logical)

    debug = root / "debug.json"
    debug_export = root / "debug"
    build("--target", "app", "-g", "--artifact-manifest", debug, "--output-dir", debug_export)
    debug_rows = receipt(debug, ["app"], debug_export)
    debug_files = debug_rows["app", host]["files"]
    if "windows-msvc" in host:
        assert any(f["role"] == "companion" and f["path"].endswith(".pdb") for f in debug_files), debug_files
        assert any(f["role"] == "companion" and f["path"].endswith(".lib") for f in debug_files), debug_files
    if "apple" in host or "darwin" in host:
        assert any(f["role"] == "debug-symbol" and "Contents/Info.plist" in f["relative_path"] for f in debug_files)
        assert any(f["role"] == "debug-symbol" and "Contents/Resources/DWARF/" in f["relative_path"] for f in debug_files)

    if args.parallel:
        read = root / "parallel.json"
        output = root / "parallel export"
        build("--target", "parallel_app", "--artifact-manifest", read, "--output-dir", output)
        parallel = receipt(read, ["parallel_app"], output)["parallel_app", host]
        assert any(f["role"] == "runtime" and "vyx_parallel" in f["path"] for f in parallel["files"]), parallel
        program = Path(parallel["primary"])
        assert subprocess.run([program], cwd=program.parent, env=env).returncode == 42

    print("Native artifact SHA-256 boundaries, companions, stable exports, and rejected overwrite/link paths verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--clang", required=True, type=Path)
    parser.add_argument("--parallel", action="store_true", help="also verify deployment of SDK parallel runtime")
    args = parser.parse_args()
    args.compiler = args.compiler.resolve()
    args.clang = args.clang.resolve()
    with tempfile.TemporaryDirectory(prefix="vyx native artifacts ") as folder:
        verify(args, Path(folder).resolve())
