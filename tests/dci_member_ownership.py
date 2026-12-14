"""Exercise native member transfers against an independently built C++ object."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SDK = HERE.parent / "tools/dci"
TOOL = (sys.executable, SDK / "dci.py")
sys.path.insert(0, str(SDK))
import dcib


def verify(root, compiler, clang):
    def run(*args, expected=0, error=None):
        result = subprocess.run(args, cwd=root, capture_output=True, text=True,
                                env=dict(os.environ, VYX_PYTHON="absent", VYX_DCI_DIRECT="absent"))
        assert result.returncode == expected, (args, result.returncode, result.stdout, result.stderr)
        if error:
            assert error in result.stderr, result.stderr
        return result.stdout

    triple = run(clang, "-dumpmachine").strip()
    if not triple.startswith("x86_64-") or not ("windows-msvc" in triple or "linux" in triple):
        print(f"No native member profile for {triple}")
        return
    src = HERE / "dci"
    flags = ["-fms-runtime-lib=dll"] if "windows" in triple else []
    cpp = (clang, "--driver-mode=g++", "-std=c++20", *flags)
    adapter = (*TOOL, "adapter", "--language", "cpp", src / "ownership.hpp", "--compiler", clang,
               "--target", triple, "--std", "c++20", "--member-api")
    placement = src / "placement.cpp"
    helper = src / "placement_helper.cpp"
    tracked = ((placement, "placement.o"), (helper, "helper.o"))
    files = (placement, helper, src / "placement_detail.hpp", src / "ownership.hpp", src / "ownership.cpp")
    original_cpp = {p: p.read_bytes() for p in files}
    run(*adapter, src / "ownership.toml", "--placement-source", placement,
        "--placement-source", helper, "-o", "api.dcib")
    overlay = "dci-api.placement.json"
    objects = ("--link-obj", "producer.o", "--link-obj", "placement.o", "--link-obj", "helper.o")
    run(*TOOL, "validate", "--strict", "api.dcib")
    convert = (*TOOL, "convert", "api.dcib", "--deny-rejected", "--module", "test.ownership")
    run(*convert, "-o", "api.vyx")
    binding = (root / "api.vyx").read_text()
    split = "fn Split(&self, item: Ticket, peer: &Host, mode: i32) -> Result<(Ticket,Ticket,i32,Host),i32>"
    for signature in (split, "fn Give() -> Result<Ticket,i32>", "fn Pair() -> Result<(i32,Ticket),i32>",
                      "fn Pack(mode: i32) -> Result<(i32,Parcel,Parcel,Parcel),i32>",
                      "fn Seed(n: i32) -> Result<(Parcel,Parcel),i32>",
                      "fn Pin(mode: i32) -> Result<(Pinned,Pinned,Pinned,Pinned),i32>",
                      "fn Init(n: i32) -> Result<Pinned,i32>", "fn Finish(item: Pinned) -> Result<i32,i32>",
                      "fn Place(mode: i32) -> Result<(i32,Pinned,Pinned,Pinned),i32>",
                      "fn Report(mode: i32) -> Result<(Pinned,Pinned),i32>",
                      "fn PlaceTicket(n: i32) -> Result<Ticket,i32>",
                      "fn Hold(peer: &Host, fail: i32)", "fn Consume(peer: Host)", "fn Take(item: Ticket,"):
        assert signature in binding, binding
    client = (compiler, src / "ownership.vyx", "--module-source", "api.vyx")
    run(*client, "--emit=llvm", "-O0", "-o", "debug.ll")
    ir = (root / "debug.ll").read_text()
    assert "@__dci_expr_" not in ir and all(name in ir for name in ("Split", "Take", "Pack", "Seed", "Pin", "Finish"))
    run(compiler, "api.vyx", "--emit=vyi", "-o", "api.vyi")
    interface = (compiler, src / "ownership.vyx", "--interface", "api.vyi")
    for level, inputs in (("O0", client), ("O2", interface)):
        run(*cpp, "-" + level, "-c", src / "ownership.cpp", "-o", "producer.o")
        for file, obj in tracked:
            run(*cpp, "-" + level, "-ivfsoverlay", overlay, "-c", file, "-o", obj)
        run(*inputs, "--emit=exe", "-" + level, *objects, "-o", level + ".exe")
    assert all(p.read_bytes() == content for p, content in original_cpp.items())
    # Linking an ordinary object for a tracked method must not silently lose
    # the successful-construction notifications on an exception path.
    for file, obj in tracked:
        run(*cpp, "-c", file, "-o", "untracked.o")
        missing = ["untracked.o" if name == obj else name for name in objects]
        run(*client, "--emit=exe", "-O0", *missing, "-o", "untracked.exe", expected=1, error="dci_place_")

    for after in ("Host::Take(item,0)?; return item.Read();",
                  "let view = &item; Host::Take(item,0)?; return view.Read();"):
        (root / "bad.vyx").write_text("module bad; use test.ownership; fn bad(item:Ticket)->Result<i32,i32> {"
                                      + after + "}")
        run(compiler, "bad.vyx", "--module-source", "api.vyx", "--emit=mir", expected=1,
            error="borrow" if "view" in after else "moved")
    for before, wrong in (("item: Ticket", "item: &Ticket"), ("peer: &Host", "peer: Host"),
                          ("&self", "&mut self"), ("peer: &Host", "peer: &mut Host"),
                          ("(Ticket,Ticket,i32,Host)", "(Ticket,i32,Ticket,Host)"),
                          ("(Ticket,Ticket,i32,Host)", "(Ticket,Ticket,i32)")):
        (root / "bad.vyx").write_text(binding.replace(split, split.replace(before, wrong)))
        run(compiler, "bad.vyx", "--emit=mir", expected=1, error="DCI member signature")

    contract = root / "api.dcib"
    original = contract.read_bytes()
    for name, index, flow in (("Hold", 0, "borrow"), ("Take", 0, "borrow_mut"), ("Split", 0, "share"),
                              ("Split", 1, "move"), ("Split", 4, "borrow"), ("Pin", 1, "borrow")):
        doc = dcib.decode(original)
        host = next(c for c in doc["exports"]["classes"] if c["name"] == "Host")
        method = next(m for m in host["members"] if m["name"] == name)
        method["params"][index]["ownership"] = flow
        contract.write_bytes(dcib.encode(doc))
        run(*TOOL, "validate", "--strict", "api.dcib", expected=1, error="ownership")
        run(*convert, "-o", "invalid.vyx", expected=2, error="ownership")
        run(*client, "--emit=mir", expected=1, error="DCI member signature")
    doc = dcib.decode(original)
    next(c for c in doc["exports"]["classes"] if c["name"] == "Host")["shared"] = False
    contract.write_bytes(dcib.encode(doc))
    run(*TOOL, "validate", "--strict", "api.dcib", expected=1, error="share requires")
    run(*client, "--emit=mir", expected=1, error="DCI member signature")
    for spelling, error in (("share Ticket", "share requires"), ("move i32", "scalar parameters")):
        bad = (src / "ownership.toml").read_text().replace("item:move Ticket", "item:" + spelling)
        (root / "bad.toml").write_text(bad)
        run(*adapter, "bad.toml", "-o", "bad.dcib", expected=2, error=error)
    for wrong, error in (('n = "test::Parcel(n)"', "out_init requires a class output"),
                         ('first = "test::Parcel(n);"', "one out_init expression")):
        bad = (src / "ownership.toml").read_text().replace('first = "test::Parcel(n)"', wrong)
        (root / "bad.toml").write_text(bad)
        run(*adapter, "bad.toml", "-o", "bad.dcib", expected=2, error=error)
    run(*adapter, src / "ownership.toml", "-o", "bad.dcib", expected=2, error="--placement-source")
    run(*adapter, src / "ownership.toml", "--placement-source", helper, "-o", "bad.dcib",
        expected=2, error="one definition of test::Host::Place")
    invalid = placement.read_text().replace('"placement_detail.hpp"', f'"{(src / "placement_detail.hpp").as_posix()}"')
    (root / "array.cpp").write_text(invalid.replace("Ticket(n);", "Ticket[2];"))
    run(*adapter, src / "ownership.toml", "--placement-source", "array.cpp", "-o", "bad.dcib",
        expected=2, error="single-object placement new")
    for replacement, error in (('["dst","dst"]', "distinct out_place"),
                               ('["n"]', "out_place requires a class output"),
                               ('{dst="flag"}', "requires dci_live_dst"),
                               ('["dst"], out_init = {dst="test::Ticket(n)"}', "cannot target the same")):
        bad = (src / "ownership.toml").read_text().replace('out_place = ["dst"]', "out_place = " + replacement)
        (root / "bad.toml").write_text(bad)
        run(*adapter, "bad.toml", "-o", "bad.dcib", expected=2, error=error)
    for artifact in ("api.dcib", "dci-api.bc", "api.vyx", "api.vyi", "producer.o", "placement.o", "untracked.o",
                     "helper.o", overlay, "dci-api.placement.0.cpp", "dci-api.placement.1.cpp"):
        (root / artifact).unlink()
    for level in ("O0", "O2"):
        run(root / (level + ".exe"), expected=42)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--clang", required=True)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-dci-transfer-") as folder:
        verify(Path(folder), options.compiler.resolve(), options.clang)
