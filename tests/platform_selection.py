"""Exercise target-selected module parts, declarations and interfaces."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main(compiler):
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        model = directory / "model.vyx"
        model.write_text('''module model;
@[platform("linux")] pub struct Entry { pub value: i32 }
@[platform(linux, darwin)] {
    extern "C" { fn abs(value:i32)->i32; }
    static let offset:i32 = 1;
    pub fn answer()->i32 {return abs(Entry { value: 41 }.value) + offset;}
}
@[platform(windows)] {
    pub struct Entry { pub other: i64 }
    static let offset:i32 = 2;
    @[platform("x86_64-pc-windows-msvc")] {
        @[platform(msvc)] pub fn answer()->i32 {return (Entry { other: 40i64 }.other as i32) + offset;}
    }
    @[platform(linux)] { use disabled.in.nested.block; }
}
@[platform("unused")] {
    use missing.in.block;
    pub fn broken(x: MissingType)->i32 {return missing(x);}
    async fn disabled(x: MissingType)->MissingType {return missing(x);}
}
@[platform("unused")] async fn no_async_runtime()->MissingType {return missing();}
''', encoding="utf-8")
        client = directory / "client.vyx"
        client.write_text("module client; use model; fn main()->i32{return answer();}", encoding="utf-8")
        disabled = directory / "disabled.vyx"
        disabled.write_text('@[platform(wasm32)] module model; use missing; fn bad()->Missing{return bad();}', encoding="utf-8")

        def run(triple, *args, ok=True):
            result = subprocess.run([compiler, *args], cwd=directory, text=True,
                                    env={**os.environ, "VYX_TARGET_TRIPLE": triple}, capture_output=True)
            if (result.returncode == 0) != ok:
                raise AssertionError((args, result.returncode, result.stderr))
            return result.stdout if ok else result.stderr

        for triple, key, absent in [("x86_64-unknown-linux-gnu", "value", "other"),
                                    ("x86_64-pc-windows-msvc", "other", "value")]:
            assert run(triple, disabled, "--emit=deps").strip() == "inactive model"
            api = run(triple, model, disabled, "--emit=vyi")
            assert key in api and absent not in api and "MissingType" not in api, api
            assert "platform.select" in run(triple, model, "--emit=effects")
            (directory / "model.vyi").write_text(api, encoding="utf-8")
            assert "interface platform target mismatch" in run("aarch64-unknown-linux-gnu", client, "--interface",
                                                               directory / "model.vyi", ok=False)
            run(triple, client, "--interface", directory / "model.vyi", "--emit=obj", "-o", directory / "client.o")
            run(triple, model, "--emit=obj", "-o", directory / "model.o")
            # The test varies semantic selection while using host-native objects.
            exe = directory / "probe.exe"
            run(triple, client, "--module-source", model, "--emit=exe", "-o", exe)
            assert subprocess.run([exe], cwd=directory).returncode == 42
            api_dir = directory / "targets" / triple
            api_dir.mkdir(parents=True)
            (api_dir / "model.vyi").write_text(api, encoding="utf-8")

        for triple in ("x86_64-unknown-linux-gnu", "x86_64-pc-windows-msvc"):
            run(triple, client, "--interface-root", directory / "targets", "--emit=obj", "-o", directory / "client.o")

        (directory / "Vyx.toml").write_text('''[project]
name = "conditional"
[targets.model]
kind = "object"
sources = ["model.vyx", "disabled.vyx"]
''', encoding="utf-8")
        for triple, key, absent in [("x86_64-unknown-linux-gnu", "value", "other"),
                                    ("x86_64-pc-windows-msvc", "other", "value")]:
            output = directory / "build" / triple
            # The graph must supply the manifest's target to both the scan
            # and compilation even when the parent process selects another.
            run("wasm32-unknown-unknown", "build", "--target", "model", "--triplet", triple, "--build-dir", output)
            api, = output.rglob("model.vyi")
            published = api.read_text(encoding="utf-8")
            assert key in published and absent not in published, published

        # Even the target exposing only the common declarations needs its own
        # interface identity when another target sees an extra module part.
        model.write_text("module model; pub fn common()->i32{return 42;}", encoding="utf-8")
        disabled.write_text('@[platform(linux)] module model; pub fn linux_only()->i32{return 1;}', encoding="utf-8")
        for triple in ("x86_64-unknown-linux-gnu", "x86_64-pc-windows-msvc"):
            output = directory / "build" / triple
            run(triple, "build", "--target", "model", "--triplet", triple, "--build-dir", output)
            api, = output.rglob("model.vyi")
            published = api.read_text(encoding="utf-8")
            assert "// vyx-platform " + triple in published and "common" in published, published
            assert ("linux_only" in published) == ("linux" in triple), published

        model.write_text('@[platform("")] fn f()->i32{return 0;}', encoding="utf-8")
        assert "empty platform selector" in run("aarch64-apple-darwin23", model, ok=False)
        model.write_text('''module model;
@[platform(linux)] {
    fn invalid() -> i32 { return unknown_name; }
}
''', encoding="utf-8")
        assert ":3:" in run("x86_64-unknown-linux-gnu", model, ok=False)
        assert 'unknown_name' not in run("x86_64-pc-windows-msvc", model)
        model.write_text('@[platform(linux)] { fn f()->i32{return 0;}', encoding="utf-8")
        assert "end" in run("x86_64-pc-windows-msvc", model, ok=False).lower()


if __name__ == "__main__":
    main(str(Path(sys.argv[1]).resolve()))
