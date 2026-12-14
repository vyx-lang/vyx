"""Opt-in Vulkan regression for the Win32 Cornell box."""
import argparse
from array import array
import ctypes as ct
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "examples/cornell-box"
SIDE = 129  # Non-integral workgroup count, including a single pixel in the last group.


def check_log(output):
    if any(marker in output for marker in ("Validation Error", "VUID-", "SYNC-HAZARD-")):
        raise AssertionError(output)


def read_film(path, side=SIDE):
    with path.open("rb") as stream:
        assert stream.readline() == b"PF\n"
        assert stream.readline() == f"{side} {side}\n".encode()
        assert stream.readline() == b"-1.0\n"
        data = array("f")
        data.frombytes(stream.read())
    assert len(data) == side * side * 3
    assert all(math.isfinite(v) and v >= 0 for v in data)
    return data


def pixel(film, x, y):
    first = ((SIDE - 1 - y) * SIDE + x) * 3
    return film[first:first + 3]


def rmse(a, b):
    return math.sqrt(math.fsum((x - y) ** 2 for x, y in zip(a, b)) / len(a))


def render(exe, work, name, samples, batch, depth=16):
    out = subprocess.check_output(
        [exe, "--render", "--size", str(SIDE), "--spp", str(samples), "--batch", str(batch),
         "--depth", str(depth), "-o", name], cwd=work, timeout=90, stderr=subprocess.STDOUT)
    check_log(out.decode(errors="replace"))
    png = (work / (name + ".png")).read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack_from(">II", png, 16) == (SIDE, SIDE)
    return read_film(work / (name + ".pfm"))


def same_output(work, name):
    for ext in ("png", "pfm"):
        assert (work / f"{name}.{ext}").read_bytes() == (work / f"medium.{ext}").read_bytes(), ext


def check_swapchain(exe, work):
    # The hidden surface is 256 square. Match its size to avoid resampling.
    sdk = os.getenv("VULKAN_SDK")
    if not sdk or not (Path(sdk) / "Bin/VkLayer_screenshot.json").is_file():
        print("Vulkan screenshot layer unavailable, omitting swapchain pixel comparison.")
        return
    side = 256
    layers = ["VK_LAYER_LUNARG_screenshot", *os.getenv("VK_INSTANCE_LAYERS", "").split(";")]
    env = dict(os.environ, VK_INSTANCE_LAYERS=";".join(dict.fromkeys(filter(None, layers))),
               VK_SCREENSHOT_FRAMES="all", VK_SCREENSHOT_DIR=str(work),
               VK_SCREENSHOT_FORMAT="USE_SWAPCHAIN_COLORSPACE")
    out = subprocess.check_output([exe, "--render", "-w", str(side), "-s", "256", "-o", "swap"],
                                  cwd=work, env=env, timeout=90, stderr=subprocess.STDOUT)
    check_log(out.decode(errors="replace"))
    magic, width, height, maximum, rgb = (work / "0.ppm").read_bytes().split(None, 4)
    assert (magic, width, height, maximum) == (b"P6", b"256", b"256", b"255")
    assert len(rgb) == 3 * side * side
    film = read_film(work / "swap.pfm", side)
    for i, value in enumerate(film):
        # Independently reproduce the output transform from bottom-up linear HDR.
        x = 2.65 * value
        y = min(1, x * (1 + x / 16) / (1 + x))
        expected = round(255 * (12.92 * y if y <= 0.0031308 else 1.055 * y ** (1 / 2.4) - 0.055))
        row, channel = divmod(i, 3 * side)
        actual = rgb[(side - 1 - row) * 3 * side + channel]
        assert abs(actual - expected) <= 1, (i, actual, expected)
    print("Verified all 65536 presented pixels against the linear film.")


def check_controls(exe, work):
    # Exercise the interactive swapchain and the actual message loop without
    # taking focus. Only address a window owned by the process created here.
    user = ct.WinDLL("user32", use_last_error=True)
    user.FindWindowExW.restype = ct.c_void_p
    user.FindWindowExW.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_wchar_p, ct.c_wchar_p]
    user.GetWindowThreadProcessId.argtypes = [ct.c_void_p, ct.POINTER(ct.c_ulong)]
    user.GetWindowTextW.argtypes = [ct.c_void_p, ct.c_wchar_p, ct.c_int]
    user.PostMessageW.argtypes = [ct.c_void_p, ct.c_uint, ct.c_size_t, ct.c_ssize_t]
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    cmd = [exe, "-w", str(SIDE), "-s", "128", "-b", "13", "-o", "window"]
    with (work / "window.log").open("wb") as log, subprocess.Popen(
            cmd, cwd=work, startupinfo=startup, stdout=log, stderr=subprocess.STDOUT) as process:
        def wait_for(probe, label):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and process.poll() is None:
                value = probe()
                if value:
                    return value
                time.sleep(0.02)
            raise AssertionError(f"Win32 window did not reach {label}")

        def find_own_window():
            hwnd = None
            pid = ct.c_ulong()
            while True:
                hwnd = user.FindWindowExW(None, hwnd, "VyxCornellWindow", None)
                if not hwnd:
                    return None
                user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
                if pid.value == process.pid:
                    return hwnd

        def title():
            text = ct.create_unicode_buffer(256)
            user.GetWindowTextW(handle, text, len(text))
            return text.value

        def press(key):
            if not user.PostMessageW(handle, 0x100, key, 0):
                raise ct.WinError(ct.get_last_error())

        try:
            handle = wait_for(find_own_window, "creation")
            wait_for(lambda: "Ready" in title(), "first complete frame")
            press(0x20)
            wait_for(lambda: "Paused" in title(), "pause")
            press(ord("R"))
            wait_for(lambda: "Ready" in title(), "restart and convergence")
            press(ord("S"))
            wait_for(lambda: (work / "window.pfm").exists(), "snapshot")
            press(0x1b)
            assert process.wait(timeout=15) == 0
        finally:
            if process.poll() is None:
                process.kill()
    check_log((work / "window.log").read_text(errors="replace"))
    same_output(work, "window")


def verify(exe, work):
    bad = subprocess.run([exe, "--spp=0"], cwd=work, timeout=10, capture_output=True)
    assert bad.returncode == 2 and b"--spp" in bad.stdout + bad.stderr
    low = render(exe, work, "low", 4, 3)
    medium = render(exe, work, "medium", 128, 13)
    render(exe, work, "single", 128, 1)
    same_output(work, "single")
    high = render(exe, work, "high", 8192, 16)
    direct = render(exe, work, "direct", 128, 13, depth=1)
    assert pixel(high, 64, 15) == array("f", [16.0, 14.7, 12.7])
    left, right = pixel(high, 12, 63), pixel(high, 116, 63)
    assert left[0] > 4 * left[1] and right[1] > 3 * right[0]
    # The ceiling receives only indirect light, the lamp lies in its plane.
    assert sum(pixel(direct, 64, 6)) == 0 and sum(pixel(high, 64, 6)) > 0.05
    a, b = rmse(low, high), rmse(medium, high)
    assert 0 < b < a / 2, (a, b)
    print(f"Linear RMSE against 8192 spp: 4 spp {a:.6f}, 128 spp {b:.6f}")
    check_swapchain(exe, work)
    check_controls(exe, work)
    print("Verified Win32 presentation, controls, linear radiance and repeatable PNG/PFM output.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--compiler", type=Path)
    choice.add_argument("--program", type=Path)
    parser.add_argument("--build-dir", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vyx-cornell-") as tmp:
        work = Path(tmp)
        if args.compiler:
            if "vk" not in os.getenv("VYX_CACAO_TESTS", "").split(","):
                print("Skipping Cornell GPU test. Set VYX_CACAO_TESTS=vk to run.")
                raise SystemExit(77)
            receipt = work / "program.txt"
            cmd = [args.compiler.resolve(), "build", "--locked", "-O2", "--artifact-file", receipt]
            if args.build_dir:
                cmd += ["--build-dir", args.build_dir.resolve()]
            env = dict(os.environ, VYX_STDLIB=str(ROOT / "stdlib"), VYX_CACAO_VULKAN="ON")
            subprocess.run(cmd, cwd=PROJECT, env=env, check=True)
            exe = Path(receipt.read_text(encoding="utf-8").strip())
        else:
            exe = args.program.resolve()
        verify(exe, work)
