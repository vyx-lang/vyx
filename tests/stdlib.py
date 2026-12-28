"""Build SDK clients through package resolution, module interfaces and native linkage."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import portable_tasks


def check_reports(output):
    # Both reports describe the same run, including an intentional failure.
    header, xml = output.split("\n", 1)
    report = json.loads(header)
    suite = ET.fromstring(xml)
    assert (report["passed"], report["failed"], report["checks"]) == (1, 1, 7)
    assert suite.tag == "testsuite" and suite.get("name") == "sdk <&>"
    assert suite.get("tests") == "2" and suite.get("failures") == "1"
    cases = suite.findall("testcase")
    assert len(cases) == len(report["cases"]) == 2
    for case, row in zip(cases, report["cases"]):
        assert case.get("name") == f'{row["name"]} #{row["round"]}'
        ns = row["elapsed_ns"]
        assert case.get("time") == f"{ns // 1000000000}.{ns % 1000000000:09d}"
    assert cases[0].find("failure") is None
    assert report["cases"][1]["name"] == '失败<&"'
    failures = report["cases"][1]["failures"]
    assert len(failures) == 2 and failures[0]["file"] == "a&b.vyx" and failures[0]["line"] == 17
    detail = cases[1].find("failure")
    assert detail.get("message") == failures[0]["message"] == 'quote " and \\ \n<&>'
    assert "a&b.vyx:17: check 1" in detail.text and "check 2: second" in detail.text


def verify(compiler, root):
    tests = Path(__file__).resolve().parent
    config = """[project]
name = "sdk_client"
default = "vec"

[dependencies]
scheduler = "std:tasks"
collections = "std:collections"
algorithms = "std:algorithm"
std_sdk = { sdk = "std:std", version = "0.1.0" }
io_sdk = "std:io"
args_sdk = "std:args"
delegates = "std:delegate"
parallel = "std:sync"
core = "std:core"
math_sdk = "std:math"
regex_sdk = "std:regex"
image_sdk = "std:stb_image"
serde_sdk = "std:serde"
testing_sdk = "std:testing"
"""
    env = dict(os.environ)
    env.pop("VYX_STDLIB", None)

    def run(*args, status=0):
        result = subprocess.run([compiler, *args], cwd=root, env=env,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode != status:
            raise AssertionError(f"{args} returned {result.returncode}\n{result.stdout}")
        return result.stdout

    targets = {"tasks": ["scheduler"], "parallel_tasks": ["scheduler"],
               "cooperative": ["scheduler", "parallel"],
               "task_control": ["scheduler", "parallel", "collections"],
               "orders": ["parallel"],
               "thread_types": ["scheduler", "parallel", "collections", "core"],
               "stackless": ["scheduler", "parallel"], "auto_frame": ["scheduler", "parallel"],
               "async_files": ["scheduler", "collections", "io_sdk"],
               "vec": ["collections"], "dict": ["collections"], "reflect": ["std_sdk"],
               "binary_heap": ["collections"], "bitset": ["collections"],
               "btree": ["collections"], "slices": ["collections", "algorithms"],
               "alloc": ["std_sdk"], "bits": ["std_sdk"], "semver": ["std_sdk"],
               "testing": ["testing_sdk", "algorithms", "collections"],
               "containers": ["collections"], "algorithm": ["algorithms", "collections"],
               "borrow_iter": ["collections", "algorithms"],
               "inventory": ["collections", "std_sdk"], "io": ["io_sdk", "collections", "scheduler"],
               "args": ["args_sdk", "parallel"],
               "delegate": ["delegates"], "jobs": ["parallel"], "sync": ["parallel", "collections"],
               "core_values": ["core"],
               "pointer": ["core"], "math": ["math_sdk"], "regex": ["regex_sdk"], "stb_image": ["image_sdk", "collections"],
               "serde": ["serde_sdk"], "serde_derive": ["serde_sdk", "collections", "serde_model"]}
    for target, deps in targets.items():
        file = f"stdlib_{target}.vyx"
        shutil.copyfile(tests / file, root / file)
        inputs = [file]
        if target == "args":
            helper = "stdlib_args_helper.vyx"
            shutil.copyfile(tests / helper, root / helper)
            inputs.append(helper)
        if target in ("jobs", "pointer", "containers"):
            native = "stdlib_jobs.c" if target == "jobs" else "stdlib_pointer.c"
            shutil.copyfile(tests / native, root / native)
            inputs.append(native)
        config += f'\n[targets.{target}]\nsources = {json.dumps(inputs)}\ndeps = {json.dumps(deps)}\n'
    shutil.copyfile(tests / "stdlib_serde_model.vyx", root / "stdlib_serde_model.vyx")
    config += '\n[targets.serde_model]\nkind = "static"\nsources = ["stdlib_serde_model.vyx"]\ndeps = ["serde_sdk", "collections"]\n'
    config += '\n[targets.pointer_affinity]\nsources = ["pointer_affinity.vyx"]\ndeps = ["core", "parallel"]\n'
    config += '\n[targets.prelude]\nsources = ["prelude.vyx"]\ndeps = []\n'
    manifest = root / "Vyx.toml"
    manifest.write_text(config, encoding="utf-8")
    graph = json.loads(run("metadata"))
    assert {edge["sdk"] for edge in graph["edges"]} == {
        "std:algorithm", "std:args", "std:collections", "std:core", "std:delegate", "std:io", "std:regex", "std:stb_image",
        "std:math", "std:serde", "std:std", "std:sync", "std:tasks", "std:testing", "std:time", "std:wasm_runtime"}
    lock = (root / "Vyx.lock").read_bytes()
    assert str(tests.parent).encode() not in lock
    # A moved SDK can consume the same lockfile.
    relocated = root / "SDK sources"
    shutil.copytree(tests.parent / "stdlib", relocated, ignore=shutil.ignore_patterns(".vyx"))
    env["VYX_STDLIB"] = str(relocated)
    # A local executor and cooperative sync primitives must work without
    # installing a parallel runtime in the target package.
    local = root / "no parallel runtime"
    local.mkdir()
    shutil.copyfile(tests / "stdlib_local_sync.vyx", local / "app.vyx")
    (local / "Vyx.toml").write_text("""[project]
name = "portable_test"
default = "app"
[dependencies]
scheduler = { sdk = "std:tasks", target = "local" }
sync = { sdk = "std:sync", target = "portable" }
[targets.app]
sources = ["app.vyx"]
deps = ["scheduler", "sync"]
""", encoding="utf-8")
    receipt = local / "app.txt"
    subprocess.run([compiler, "build", "--artifact-file", receipt], cwd=local, env=env, check=True)
    binary = Path(receipt.read_text(encoding="utf-8").strip())
    assert not any("vyx_parallel" in p.name or "tbb" in p.name for p in binary.parent.iterdir())
    assert subprocess.run([binary], cwd=local, env=env, timeout=20).returncode == 42
    portable_tasks.verify(compiler, root / "no-tbb workers", env)
    # Single-file compilation also consults the installed SDK. Changing only
    # the relocated prelude must not require rebuilding the compiler.
    prelude = relocated / "prelude" / "String.vyx"
    with prelude.open("a", encoding="utf-8") as stream:
        stream.write("\nimpl String { pub fn sdk_marker(&self) -> usize { self.len() + 39 } }\n")
    probe = root / "prelude.vyx"
    probe.write_text('module sdk_client_probe;\nstruct Vec { n: i32 }\n'
                     'fn main() -> i32 { let v = Vec { n: 42 }; let text = String::from("界"); '
                     'if (v.n != 42) { return 1; } return text.sdk_marker() as i32; }\n', encoding="utf-8")
    sample = root / ("prelude.exe" if os.name == "nt" else "prelude")
    run(probe, "--emit=exe", "-o", sample)
    assert subprocess.run([sample], cwd=root, timeout=15).returncode == 42
    run("run", "--target", "prelude", "--locked", status=42)
    prelude.write_text(prelude.read_text(encoding="utf-8").replace("self.len() + 39", "self.len() + 40"),
                       encoding="utf-8")
    run("run", "--target", "prelude", "--locked", status=43)
    for target in targets:
        if target == "args":
            receipt = root / "args-artifact.txt"
            run("build", "--target", target, "--locked", "--artifact-file", receipt)
            executable = Path(receipt.read_text(encoding="utf-8").strip())
            options = ["--verbose", "输入 文件", "--name=张三🌱", "--name", "新名字", "--empty=",
                       "--expr=a=b", "-o", "out file", "--limit", "-12", "-v", "--missing", "--",
                       "--name=hidden", "", "-", "a;b", 'space "quoted" tail\\', "--"]
            cases = [([], 42), (options, 42)]
            if os.name == "posix":
                cases.append(([b"--valid=first", b"\xff"], 43))
            for arguments, expected in cases:
                result = subprocess.run([executable, *arguments], cwd=root, env=env, timeout=15)
                assert result.returncode == expected, result
            run("run", "--target", target, "--locked", "--", *options, status=42)
        elif target == "testing":
            receipt = root / "testing-artifact.txt"
            run("build", "--target", target, "--locked", "--artifact-file", receipt)
            executable = Path(receipt.read_text(encoding="utf-8").strip())
            result = subprocess.run([executable, "report"], cwd=root, env=env, timeout=20,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            assert result.returncode == 42, result
            check_reports(result.stdout.decode("utf-8"))
        elif target == "async_files":
            receipt = root / "async-files-artifact.txt"
            run("build", "--target", target, "--locked", "--artifact-file", receipt)
            executable = Path(receipt.read_text(encoding="utf-8").strip())
            assert subprocess.run([executable], cwd=root, env=env, timeout=30).returncode == 42
        elif target == "io":
            receipt = root / "io-artifact.txt"
            run("build", "--target", target, "--locked", "--artifact-file", receipt)
            executable = Path(receipt.read_text(encoding="utf-8").strip())
            with (root / "scalars.utf8").open("wb") as scalars:
                for start in range(0, 0x110000, 0x800):
                    if start != 0xD800:
                        scalars.write("".join(map(chr, range(start, start + 0x800))).encode("utf-8"))
            process = subprocess.run([executable, "测试参数"], cwd=root, env=env,
                                     text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            assert (process.returncode, process.stdout) == (42, "std.io\n"), process
        elif target in ("jobs", "sync", "parallel_tasks", "cooperative", "task_control", "orders", "thread_types", "stackless", "auto_frame"):
            receipt = root / f"{target}-artifact.txt"
            run("build", "--target", target, "--locked", "--artifact-file", receipt)
            executable = Path(receipt.read_text(encoding="utf-8").strip())
            product = root / f"moved {target} application"
            shutil.copytree(executable.parent, product)
            assert any(product.glob("*vyx_parallel.*"))
            result = subprocess.run([product / executable.name], cwd=product, env=env, timeout=20)
            assert result.returncode == 42, result
        else:
            run("run", "--target", target, "--locked", status=42)
    std_interfaces = next(path for path in root.glob(".vyx/build/*/*/work/vyx/modules/interfaces")
                          if (path / "std" / "alloc.vyi").is_file())
    invalid_std = root / "std_diagnostic.vyx"
    for module, body, diagnostic in (
        ("bits", "fn bad() -> usize { return count_ones(1.5); }", "does not implement required trait"),
        ("alloc", "fn bad() -> Result<Allocation<'static>,AllocError> { let a = Allocator::system(); "
         "return a.allocate(Layout::of::<u8>()); }", "borrow outlives its owner"),
        ("alloc", "fn bad(a: Allocation) -> usize { let moved = a; return a.len(); }", "moved"),
        ("semver", "fn bad(v: SemVer) -> &'static str { return v.major(); }", "borrow outlives its owner"),
    ):
        invalid_std.write_text(f"module invalid; use std.{module};\n{body}\n", encoding="utf-8")
        error = run(invalid_std, "--interface-root", std_interfaces, "--emit=mir", status=1)
        assert diagnostic in error, error
    testing_interfaces = next(path for path in root.glob(".vyx/build/*/*/work/vyx/modules/interfaces")
                              if (path / "std" / "testing.vyi").is_file())
    for body, diagnostic in (
        ('fn bad() -> void { var s = TestSuite::new(); let n = 2; '
         's.add("bad", [&n](t) { t.check(*n > 0, "a"); }); }', "static borrow"),
        ("fn bad(m: &mut Mock<i32,i32>) -> i32 { let last = m.argument(0); m.reset(); "
         "return match last { case Some(n) => *n, default => 0 }; }", "borrowed"),
        ("fn bad() -> Mock<i32,i32> { let n = 1; return Mock<i32,i32>::new([&n](x){ *n + *x }); }",
         "borrow outlives"),
    ):
        invalid_std.write_text(f"module invalid; use std.testing;\n{body}\n", encoding="utf-8")
        error = run(invalid_std, "--interface-root", testing_interfaces, "--emit=mir", status=1)
        assert diagnostic in error, error
    args_interfaces = next(path for path in root.glob(".vyx/build/*/*/work/vyx/modules/interfaces")
                           if (path / "std" / "args.vyi").is_file())
    args_case = root / "args_diagnostic.vyx"
    for definition, diagnostic in (
        ("fn bad() -> void { let all = Args::all(); all.clear(); }", "write requires exclusive borrow"),
        ("fn bad() -> ArgIter<'static> { let tmp = String::from(\"out\"); return Args::values(tmp.as_str()); }",
         "borrow outlives its owner"),
    ):
        args_case.write_text("module invalid; use std.args;\n" + definition + "\n", encoding="utf-8")
        error = run(args_case, "--interface-root", args_interfaces, "--emit=mir", status=1)
        assert diagnostic in error, error
    serde_interfaces = next(path for path in root.glob(".vyx/build/*/*/work/vyx/modules/interfaces")
                            if (path / "std" / "serde.vyi").is_file())
    math_interfaces = next(path for path in root.glob(".vyx/build/*/*/work/vyx/modules/interfaces")
                           if (path / "std" / "math.vyi").is_file())
    math_case = root / "math_diagnostic.vyx"
    for definition, diagnostic in (
        ("fn bad(x:matrix<f32,2,2>) -> Matrix<f32,2,2> { x }", "struct type mismatch"),
        ("fn bad(a:Matrix<i32,2,3>, b:Matrix<i32,2,4>) -> void { a.matmul(&b); }", "expected 3, found 2"),
        ("fn bad(a:Vector<i32,3>) -> void { a.reshape::<2,2>(); }", "same number of elements"),
        ("fn bad(a:Vector<i32,3>) -> void { var v=a.slice(0,2); v[0]=4; }", "exclusive reference result"),
        ("fn bad() -> i32 { var a=Vector<i32,3>::zeros(); let v=a.slice(0,2); a[0]=4; *v[0] }", "owner is borrowed"),
        ("fn bad() -> i32 { var a=Matrix<i32,2,2>::zeros(); var v=a.column_mut(0); let y=a[1][1]; *v[0]+y }", "exclusively borrowed"),
        ("fn bad() -> Slice<i32,Vector<i32,2>> { let a=Vector<i32,2>::zeros(); a.slice(0,2) }", "borrow outlives its owner"),
    ):
        math_case.write_text("module invalid; use std.math;\n" + definition + "\n", encoding="utf-8")
        error = run(math_case, "--interface-root", math_interfaces, "--emit=mir", status=1)
        assert diagnostic in error, error
    serde_case = root / "serde_diagnostic.vyx"
    for protocol, definition in (
        ("Serialize", "struct Invalid { value: Opaque }"),
        ("Deserialize", "enum Invalid { Found { value: Opaque } }"),
    ):
        serde_case.write_text("module invalid; use std.serde;\n"
                              "struct Opaque { id: i32 }\n"
                              f"#[derive({protocol})]\n{definition}\n", encoding="utf-8")
        error = run(serde_case, "--interface-root", serde_interfaces, "--emit=mir", status=1)
        assert "serde_diagnostic.vyx:3:" in error and f"must implement {protocol}" in error, error
    for definition, diagnostic in (
        ('struct Bad { @[serde(rename="b")] a: i32, b: i32 }', "duplicate serde wire name"),
        ('enum Bad { @[serde(rename="B")] A, B }', "duplicate serde wire name"),
        ('enum Bad { @[serde(default)] A }', "serde variants only accept rename"),
        ('struct Bad { @[serde(skip)] a: Opaque }', "serde field must implement Default"),
        ('struct Bad { @[serde(rename="a", rename="b")] a: i32 }', "duplicate serde rename"),
        ('struct Bad { name: &str }', "borrowed string fields cannot be deserialized"),
    ):
        serde_case.write_text("module invalid; use std.serde;\nstruct Opaque { n: i32 }\n"
                              f"#[derive(Serialize, Deserialize)] {definition}\n", encoding="utf-8")
        error = run(serde_case, "--interface-root", serde_interfaces, "--emit=mir", status=1)
        assert diagnostic in error, error
    serde_case.write_text("module shadow; use std.serde;\n"
                          "struct Result { local: i32 }\n"
                          "#[derive(Serialize, Deserialize)] struct Model { value: i32 }\n"
                          "fn finish() -> i32 { let result = json_from_str::<Model>(\"{\\\"value\\\":42}\"); "
                          "return match result { case Ok(value) => value.value, default => 0 }; }\n", encoding="utf-8")
    run(serde_case, "--interface-root", serde_interfaces, "--emit=mir", "-o", root / "serde_shadow.mir")
    affinity = root / "pointer_affinity.vyx"
    for setup, misuse in (
        ("let handle = Rc<i32>::new(42);", "handle.get();"),
        ("let owner = Rc<i32>::new(42); let handle = owner.downgrade();", "handle.upgrade();"),
    ):
        affinity.write_text("module pointer_affinity; use std.core; use std.sync;\n"
                            "fn cross_thread() -> Result<(), SyncError> {\n"
                            f"    {setup}\n"
                            f"    let job = spawn_void([handle]() {{ {misuse} }})?;\n"
                            "    return job.join();\n}\n"
                            "fn main() -> i32 { cross_thread(); return 99; }\n", encoding="utf-8")
        output = run("build", "--target", "pointer_affinity", "--locked", status=1)
        assert "does not implement Send" in output and "handle" in output, output
    assert lock == (root / "Vyx.lock").read_bytes()
    callback_sources = [arg for pkg in ("delegate", "collections")
                        for path in sorted((relocated / pkg).glob("*.vyx"))
                        for arg in ("--module-source", str(path))]
    invalid = root / "invalid_callback.vyx"
    for body, diagnostic in (
        ("fn bad() -> Delegate<i32> { let n = 1; return Delegate<i32>::bind([&n](){ *n; }); }", "borrow"),
        ("fn bad() -> void { let n = 1; var e = Event<>::new(); e.subscribe([&n](){ *n; }); }", "static borrow"),
        ("fn bad() -> i32 { let d = Delegate<i32>::bind([](){ 1; }); let other = d; return d(); }", "moved"),
        ("struct Unique { value: String } fn bad() -> void { var e = Event<Unique>::new(); "
         "e.emit(Unique { value: String::from(\"x\") }); }", "requires Copy or Clone"),
        ("fn bad() -> void { var n = 1; var e = Event<&mut i32>::new(); e.emit(&mut n); }", "requires Copy or Clone"),
    ):
        invalid.write_text("module invalid; use std.delegate; " + body, encoding="utf-8")
        error = run(invalid, *callback_sources, "--emit=mlir", status=1)
        assert diagnostic in error, error
    # Use the same separate modules as clients. Combining all private FFI
    # declarations into one compilation would redeclare rt_panic.
    sync_interfaces = next(path for path in root.glob(".vyx/build/*/*/work/vyx/modules/interfaces")
                           if (path / "std" / "sync.vyi").is_file())
    sync_sources = ["--interface-root", sync_interfaces]
    for body, diagnostic in (
        ("fn bad(p: *i32) -> void { spawn([p]() { *p }); }", "does not implement Send"),
        ("fn bad(p: *i32) -> void { let f = [p]() { *p }; spawn([f]() { f() }); }", "does not implement Send"),
        ("fn bad() -> void { spawn([]() { new(42) }); }", "does not implement Send"),
        ("fn bad(f: fn_once<'static>() -> i32) -> void { spawn(f); }", "Send environment"),
        ("fn bad(p: *i32) -> void { var g = JobGraph::new(); g.add([p]() { *p = 42; }); }",
         "does not implement Send"),
        ("fn bad(m: Mutex<Rc<i32>>) -> void { spawn_void([m]() { m.lock(); }); }", "does not implement Send"),
        ("fn bad(w: WeakArc<Rc<i32>>) -> void { spawn_void([w]() { w.upgrade(); }); }", "does not implement Send"),
        ("fn bad(tx: Sender<Vec<Rc<i32>>>) -> void { spawn_void([tx]() { tx.close(); }); }",
         "does not implement Send"),
        ("struct Bad { x: Option<([Weak<i32>; 2],i32)> } fn bad(b: Bad) -> void { spawn_void([b]() {}); }",
         "does not implement Send"),
        ("fn bad(local: Task<i32>) -> void { spawn([local]() { await local }); }", "does not implement Send"),
        ("async fn bad()->i32 { static let a = await delay(1); return 0; }", "static initializer cannot suspend"),
        ("blocking async fn bad()->i32 { return 42; }", "blocking async is not supported"),
        ("parallel blocking async fn bad()->i32 { return 42; }", "blocking async is not supported"),
        ("parallel async fn bad(x: Rc<i32>) -> void { x.get(); }", "does not implement Send"),
        ("parallel async fn bad() -> Rc<i32> { return Rc<i32>::new(1); }", "does not implement Send"),
        ("movable parallel async fn bad()->i32 { let x=Rc<i32>::new(1); yieldNow(); return 0; }",
         "does not implement Send"),
        ("movable parallel async fn bad()->i32 { let p=new(1); yieldNow(); delete(p); return 0; }",
         "does not implement Send"),
        ("fn bad() -> void { frameMoveYield(); }", "compiler-only ABI"),
        ("movable parallel async fn bad()->i32 { let n=if (true) { yieldNow(); } else { yieldNow(); }; return 0; }",
         "statement-only scope"),
        ("impl Send for Rc<i32> {}", "module defining the record"),
        ("struct Handle { p: rawptr } impl Send for Handle {}", "requires @[thread_contract"),
        ('struct Handle { p: rawptr } @[thread_contract("")] impl Send for Handle {}', "nonempty invariant string"),
        ('@[thread_contract("invalid")] struct Handle { p: rawptr }', "requires a Send or Sync implementation"),
        ('struct Handle { p: rawptr } @[thread_contract("invalid")] impl Handle {}', "requires a Send or Sync implementation"),
        ("struct Handle { p: rawptr } @[thread_contract(\"unique handle\")] impl Send for Handle {} "
         "fn share<T>(v: T) -> void where T: Sync {} fn bad(v: Handle) -> void { share(v); }",
         "does not implement Sync"),
        ("struct Handle { p: rawptr } @[thread_contract(\"unique handle\")] impl Send for Handle {} "
         "fn bad(v: Arc<Handle>) -> void { spawn_void([v]() { v.get(); }); }", "does not implement Send"),
    ):
        invalid.write_text("module invalid; use std.sync; use std.tasks; use std.core; use std.collections; "
                           + body, encoding="utf-8")
        error = run(invalid, *sync_sources, "--emit=mir", status=1)
        assert diagnostic in error, (body, error)
    for body, diagnostic in (
        ("fn bad() -> void { var g = JobGraph::new(); var n = 0; "
         "g.add([&mut n](){ *n = 1; }); }", "static borrow"),
        ("fn bad(f: fn() -> Result<(),i32>) -> void { var g = JobGraph::new(); "
         "g.add_fallible(f); }", "static borrow"),
        ("fn bad(g: JobGraph) -> void { g.submit(1); g.run(1); }", "moved"),
        ("fn bad(h: JobRun) -> void { h.wait(); h.wait(); }", "moved"),
    ):
        invalid.write_text("module invalid; use std.sync; " + body, encoding="utf-8")
        error = run(invalid, *sync_sources, "--emit=mlir", status=1)
        assert diagnostic in error, error
    for body, diagnostic in (
        ("fn bad() -> void { let n = 1; spawn([&n](){ *n; }); }", "static borrow"),
        ("fn bad() -> Result<JoinHandle<&'static str>, SyncError> { let text = String::from(\"owned\"); "
         "return spawn([text](){ return text.as_str(); }); }", "borrow"),
        ("fn bad(h: JoinHandle<i32>) -> void { h.join(); h.join(); }", "moved"),
        ("fn bad() -> &'static i32 { let owner = Arc<i32>::new(1); return owner.get(); }", "borrow"),
        ("fn bad() -> i32 { var owner = Arc<i32>::new(1); *owner = 2; return *owner; }", "deref_mut"),
        ("fn bad(weak: WeakArc<i32>) -> void { let moved = weak; weak.upgrade(); }", "moved"),
        ("fn bad(m: &Mutex<i32>) -> &i32 { return m.with_lock::<&i32>([](p: &mut i32) -> &i32 { return &*p; }); }",
         "borrow"),
        ("fn bad(m: &RwLock<i32>) -> &i32 { return m.with_read::<&i32>([](p: &i32) -> &i32 { return p; }); }",
         "borrow"),
        ("fn bad(m: &Mutex<i32>) -> &i32 { let g = m.lock(); return g.get(); }", "borrow"),
        ("fn bad(m: &RwLock<i32>) -> &mut i32 { var g = m.write(); return g.get_mut(); }", "borrow"),
    ):
        invalid.write_text("module invalid; use std.sync; " + body, encoding="utf-8")
        error = run(invalid, *sync_sources, "--emit=mlir", status=1)
        assert diagnostic in error, error
    for body, diagnostic in (
        ("fn bad() -> &'static i32 { let boxed = Box<i32>::new(1); return boxed.get(); }", "borrow"),
        ("fn bad() -> &'static i32 { let owner = Rc<i32>::new(1); return owner.get(); }", "borrow"),
        ("fn bad() -> i32 { let boxed = Box<i32>::new(1); let view = boxed.get(); "
         "let value = boxed.into_inner(); return value + *view; }", "borrow"),
        ("fn bad() -> i32 { var owner = Rc<i32>::new(1); let view = owner.get_mut(); "
         "let cloned = owner.clone(); return match view { case Some(value) => *value, default => 0 }; }",
         "exclusively borrowed"),
        ("fn bad(owner: Rc<i32>) -> usize { let moved = owner; return owner.strong_count(); }", "moved"),
        ("fn bad(weak: Weak<i32>) -> usize { let moved = weak; return weak.strong_count(); }", "moved"),
    ):
        invalid.write_text("module invalid; use std.core; " + body, encoding="utf-8")
        error = run(invalid, "--module-source", relocated / "core" / "Pointer.vyx", "--emit=mlir", status=1)
        assert diagnostic in error, error
    # Public element references must keep the vector borrowed across growth.
    invalid = root / "borrow.vyx"
    sources = [arg for path in sorted((relocated / "collections").glob("*.vyx"))
               for arg in ("--module-source", str(path))]
    for element, value, read in (("i32", "42", "*item"), ("String", 'String::from("next")', "str_len(item)")):
        invalid.write_text(f"""module borrower; use std.collections;
fn invalid(v: &mut Vec<{element}>) -> i32 {{
    let item = v.at(0); v.push({value}); return {read};
}}
""", encoding="utf-8")
        assert "borrow" in run(invalid, *sources, "--emit=mlir", status=1).lower().split(": ", 1)[-1]
    for body, diagnostic in (
        ("fn bad(d: &mut Deque<i32>) -> i32 { let element = d.at(0); d.push_front(1); return *element; }",
         "borrow"),
        ("fn bad(s: &mut Set<i32>) -> i32 { let key = 1; let item = s.get(&key); s.clear(); "
         "return match item { case Some(value) => *value, case None => 0, }; }", "borrow"),
        ("fn bad(q: Queue<i32>) -> usize { for item in q { break; } return q.len(); }", "moved"),
        ("fn bad(h: &mut BinaryHeap<i32>) -> i32 { let top = h.peek(); h.pop(); "
         "return match top { case Some(value) => *value, case None => 0, }; }", "borrow"),
        ("fn bad(h: BinaryHeap<i32>) -> usize { let sorted = h.into_sorted_vec(); return h.len(); }", "moved"),
        ("fn bad(b: &mut BitSet) -> void { let it = b.iter(); b.clear(); for i in it { break; } }", "borrow"),
        ("fn bad(b: BitSet) -> usize { let it = b.into_iter(); return b.len(); }", "moved"),
        ("fn bad(m: &mut BTreeMap<i32,i32>) -> i32 { let k = 1; let v = m.get(&k); m.remove(&k); "
         "return match v { case Some(n) => *n, case None => 0, }; }", "borrow"),
        ("fn bad(m: BTreeMap<i32,i32>) -> void { var t = m; for (k,v) in &mut t { *k = *v; } }",
         "write requires exclusive borrow"),
        ("fn bad(s: BTreeSet<i32>) -> void { var t = s; for k in &mut t { *k = 1; } }",
         "write requires exclusive borrow"),
        ("fn bad(m: BTreeMap<i32,i32>) -> void { var t = m; let a = 1; let z = 3; "
         "for pair in t.range(&a,&z) { t.clear(); } }", "borrow"),
        ("fn bad(v: &mut Vec<i32>) -> usize { let s = v.as_slice(); v.push(2); return s.len(); }", "borrow"),
        ("fn bad(v: &mut Vec<i32>) -> void { var s = v.as_mut_slice(); v.clear(); s[0] = 42; }", "borrow"),
        ("fn bad() -> Slice<'static,i32> { let a = [1,2,3]; return slice(&a,0,1); }", "borrow"),
        ("fn bad(v: &Vec<i32>) -> void { var s = v.as_slice(); s[0] = 1; }", "exclusive reference"),
        ("fn bad(v: &mut Vec<i32>) -> i32 { var s = v.as_mut_slice(); var inner = s.slice_mut(0,1); "
         "s[0] = 2; return *inner[0]; }", "owner is borrowed"),
    ):
        invalid.write_text("module borrower; use std.collections; " + body, encoding="utf-8")
        error = run(invalid, *sources, "--emit=mlir", status=1)
        assert diagnostic in error, error
    for body, diagnostic in (
        ("fn bad(v: Vec<i32>) -> void { var data = v; for x in &data { data.reserve(100); break; } }",
         "owner is borrowed"),
        ("fn bad(v: Vec<i32>) -> void { var data = v; for x in &mut data { data.remove(0); } }",
         "owner is borrowed"),
        ("fn bad(v: Vec<i32>) -> void { for x in &v { *x += 1; } }", "write requires exclusive borrow"),
        ("fn bad(q: Queue<i32>) -> void { var queue = q; for item in &queue { queue.pop(); } }", "owner is borrowed"),
        ("fn bad(d: Deque<i32>) -> void { var ring = d; for item in &mut ring { ring.push_front(1); } }",
         "owner is borrowed"),
        ("fn bad(s: Stack<i32>) -> void { var stack = s; for item in &stack { stack.clear(); } }",
         "owner is borrowed"),
        ("fn bad(d: Dict<i32,i32>) -> void { var map = d; for (key, value) in &mut map { *key = *value; } }",
         "write requires exclusive borrow"),
        ("fn bad(d: Dict<i32,i32>) -> void { for (key, value) in &d { *value += *key; } }",
         "write requires exclusive borrow"),
        ("fn bad(d: Dict<i32,i32>) -> void { var map = d; for (key, value) in &mut map { map.remove(key); } }",
         "owner is borrowed"),
        ("fn bad(s: Set<i32>) -> void { var set = s; for item in &mut set { *item = 2; } }",
         "write requires exclusive borrow"),
        ("fn bad(s: Set<i32>) -> void { for item in &s { *item = 2; } }", "write requires exclusive borrow"),
        ("fn bad(s: Set<i32>) -> void { var set = s; for item in &mut set { set.insert(1); } }", "owner is borrowed"),
        ("fn bad(v: Vec<i32>) -> i32 { var data = v; var cursor = (&mut data).iter(); "
         "let item = cursor.next(); cursor.next(); return match item { case Some(x) => *x, case None => 0, }; }",
         "owner is borrowed"),
        ("fn bad(v: &Vec<i32>) -> &i32 { for item in v { return item; } return v.at(0); }",
         "borrow outlives its owner"),
        ("struct Pair { value: i32 } fn bad(p: &mut Pair) -> (&i32, &mut i32) "
         "{ return (&p.value, &mut p.value); }", "owner is borrowed in this expression"),
    ):
        invalid.write_text("module borrower; use std.collections;\n" + body, encoding="utf-8")
        error = run(invalid, *sources, "--emit=mlir", status=1)
        assert diagnostic in error, error
    task_source = relocated / "tasks" / "tasks.vyx"
    parallel_source = relocated / "tasks" / "platform" / "parallel.vyx"
    tbb_source = relocated / "tasks" / "platform" / "tbb.vyx"
    if sys.platform == "linux":
        # The optional Android backend resolves precisely the same C ABI.
        # Run that binding against the native worker-pool build as well.
        dynamic = root / "dynamic_workers"
        run(root / "stdlib_parallel_tasks.vyx", "--module-source", task_source,
            "--module-source", parallel_source, "--module-source", tbb_source.with_name("tbb_dynamic.vyx"),
            "--emit=exe", "-o", dynamic)
        backend = root / "moved parallel_tasks application"
        result = subprocess.run([dynamic], cwd=root, timeout=20, env=dict(env, LD_LIBRARY_PATH=str(backend)))
        assert result.returncode == 42, result
    for body, diagnostic in (
        ("fn bad() -> void { let n=1; spawn_parallel([&n](){ *n }); }", "static borrow"),
        ("fn bad(pool: &TaskPool) -> void { let n=1; let f=[&n](){*n}; pool.spawn(f); }", "static borrow"),
        ("parallel async fn read(s:&str) -> i32 { str_len(s) } "
         "fn bad() -> i32 { let s=String::from(\"temp\"); return await read(&s); }", "static borrow"),
        ("fn bad() -> Task<&str> { let s=String::from(\"temp\"); "
         "return spawn_parallel([s](){ s.as_str() }); }", "borrow outlives"),
        ("fn bad() -> i32 { let t=spawn_parallel([](){42}); let x=await t; return await t; }", "moved"),
    ):
        invalid.write_text("module invalid; use std.tasks; " + body, encoding="utf-8")
        error = run(invalid, "--module-source", task_source, "--module-source", parallel_source,
                    "--module-source", tbb_source, "--emit=mlir", status=1)
        assert diagnostic in error, error
    for body, diagnostic in (
        ("async fn f(v: &mut i32)->i32 { yieldNow(); return *v; } "
         "fn main()->i32 { var x=1; return await f(&mut x); }", "borrow"),
        ("async fn f()->i32 { return 1; } "
         "fn main()->i32 { let x=f(); let a=await x; return await x; }", "moved"),
        ("fn main()->i32 { return await 12; }", "await requires"),
        ("fn main()->i32 { let x=spawn_frame_with(new(taskInput((42,))), "
         "new([](a:(i32,),out:*i32,written:*i32)->i32 { return 42; })); return await x; }",
         "compiler-only ABI"),
    ):
        invalid.write_text("module invalid; use std.tasks; " + body, encoding="utf-8")
        assert diagnostic in run(invalid, "--module-source", task_source, "--emit=mlir", status=1)
    # The parser lowers async signatures and task entries before type checking.
    # Report errors against the original source, even for a single-line body.
    body = "async fn invalid() -> i32 { return await 123; }"
    invalid.write_text("module invalid; use std.tasks;\n" + body, encoding="utf-8")
    error = run(invalid, "--module-source", task_source, "--emit=mlir", status=1)
    assert f":2:{body.index(';') + 1}: error[E0002]: await requires" in error, error
    manifest.write_text(config.replace('sdk = "std:std"', 'sdk = "std:std", path = "."'), encoding="utf-8")
    assert "dependency source" in run("metadata", status=1)
    manifest.write_text(config.replace("std:collections", "std:missing"), encoding="utf-8")
    assert "SDK package is not installed" in run("metadata", status=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-stdlib-") as scratch:
        verify(args.compiler.resolve(strict=True), Path(scratch))
