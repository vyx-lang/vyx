"""Link Vyx operator calls with independently compiled C++ implementations."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DCI = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--clang", required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve()
    triple = subprocess.check_output([args.clang, "-dumpmachine"], text=True).strip()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)

        def run(*command, expected=0):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                    env=dict(os.environ, VYX_PYTHON="missing-python"))
            assert result.returncode == expected, (command, result.returncode, result.stdout, result.stderr)
            return result

        (root / "numbers.hpp").write_text("""#pragma once
#include <cstddef>
struct Number {
    int n;
    explicit Number(int n) noexcept;
    virtual ~Number() noexcept;
    int operator+() const noexcept;
    virtual int operator+(int rhs) const & noexcept;
    int operator+(int rhs) const && noexcept;
    Number operator+(const Number& rhs) const noexcept;
    friend Number operator-(const Number& left, int right) noexcept;
    int operator*(int rhs) const noexcept;
    int operator~() const noexcept;
    int operator<<(int rhs) const noexcept;
    bool operator==(const Number& rhs) const noexcept;
    bool operator>(const Number& rhs) const noexcept;
    Number& operator=(const Number& rhs) noexcept;
    Number& operator+=(const Number& rhs) noexcept;
    int operator()(int n, bool positive) const noexcept;
    int operator[](int index) const noexcept;
    bool operator&&(const Number& rhs) const noexcept;
};
struct Adjusted : Number {
    explicit Adjusted(int n) noexcept;
    ~Adjusted() noexcept override;
    int operator+(int rhs) const & noexcept override;
};
struct View {
    int data[2];
    int& operator[](std::size_t index) noexcept;
    const int& operator[](std::size_t index) const noexcept;
    int& operator*() noexcept;
    const int& operator*() const noexcept;
    const int& operator[](long long index) const noexcept;
};
namespace metrics {
struct Pair {
    int left, right;
    Pair operator+(Pair other) const noexcept;
    Pair& operator+=(int n) noexcept;
    int operator()() const noexcept;
};
Pair operator-(Pair left, Pair right) noexcept;
}
/* dci-ownership
{"Number::operator=(const Number&)":{"return":"borrow"},
 "Number::operator+=(const Number&)":{"return":"borrow"},
 "metrics::Pair::operator+=(int)":{"return":"borrow"},
 "View::operator[](std::size_t)":{"return":"borrow","borrow_from":"receiver"},
 "View::operator[](std::size_t) const":{"return":"borrow","borrow_from":"receiver"},
 "View::operator*()":{"return":"borrow","borrow_from":"receiver"},
 "View::operator*() const":{"return":"borrow","borrow_from":"receiver"},
 "View::operator[](long long) const":{"return":"borrow"}}
dci-ownership-end */
""", encoding="utf8")
        (root / "numbers.cpp").write_text("""#include "numbers.hpp"
static int destroyed;
Number::Number(int n) noexcept : n(n) {}
Number::~Number() noexcept { ++destroyed; }
int Number::operator+() const noexcept { return n + 2; }
int Number::operator+(int rhs) const & noexcept { return n + rhs + 3; }
int Number::operator+(int rhs) const && noexcept { return n + rhs + 100; }
Number Number::operator+(const Number& rhs) const noexcept { return Number(n + rhs.n); }
Number operator-(const Number& left, int right) noexcept { return Number(left.n - right); }
int Number::operator*(int rhs) const noexcept { return n * rhs; }
int Number::operator~() const noexcept { return ~n; }
int Number::operator<<(int rhs) const noexcept { return n << rhs; }
bool Number::operator==(const Number& rhs) const noexcept { return n == rhs.n; }
bool Number::operator>(const Number& rhs) const noexcept { return n > rhs.n; }
Number& Number::operator=(const Number& rhs) noexcept { n = rhs.n + 4; return *this; }
Number& Number::operator+=(const Number& rhs) noexcept { n += rhs.n; return *this; }
int Number::operator()(int k, bool positive) const noexcept { return positive ? n + k : n - k; }
int Number::operator[](int index) const noexcept { return n + index * 2; }
bool Number::operator&&(const Number& rhs) const noexcept { return n && rhs.n; }
Adjusted::Adjusted(int n) noexcept : Number(n) {}
Adjusted::~Adjusted() noexcept = default;
int Adjusted::operator+(int rhs) const & noexcept { return n + rhs + 40; }
int& View::operator[](std::size_t index) noexcept { return data[index]; }
const int& View::operator[](std::size_t index) const noexcept { return data[index]; }
int& View::operator*() noexcept { return data[0]; }
const int& View::operator*() const noexcept { return data[0]; }
const int& View::operator[](long long) const noexcept { static const int outside = 1; return outside; }
namespace metrics {
Pair Pair::operator+(Pair other) const noexcept { return {left + other.left, right + other.right}; }
Pair& Pair::operator+=(int n) noexcept { left += n; right += n * 2; return *this; }
int Pair::operator()() const noexcept { return left + right; }
Pair operator-(Pair left, Pair right) noexcept { return {left.left - right.left, left.right - right.right}; }
}
extern "C" int drops() noexcept { return destroyed; }
""", encoding="utf8")
        adapter = (*DCI, "adapter", "--language", "cpp", "numbers.hpp", "--toolchain", "clang",
                   "--compiler", args.clang, "--extractor", args.clang, "--target", triple,
                   "--boundary", "shared_abi")
        run(*adapter, "-o", "numbers.dcib")
        run(*adapter, "--export-type", "Number", "--export-type", "metrics::Pair",
            "--export-function", "operator-", "-o", "selected.dcib")
        run(*DCI, "decode", "selected.dcib", "selected.json")
        names = [s["name"] for s in json.loads((root / "selected.json").read_text(encoding="utf8"))["exports"]["symbols"]
                 if s["kind"] == "function"]
        assert names == ["operator-"], names
        converted = run(*DCI, "convert", "numbers.dcib", "--module", "unused", "-o", "unused.vyx")
        assert "operator-: use class-stub" in converted.stderr, converted.stderr
        generated = run(*DCI, "class-stub", "numbers.dcib", "--header", "numbers.hpp",
                        "--compiler", args.clang, "--class", "Number", "--class", "Adjusted",
                        "--class", "metrics::Pair", "--class", "View",
                        "--module", "native.numbers", "--output-dir", "binding")
        assert "Number::operator&&: no corresponding Vyx operator" in generated.stderr, generated.stderr
        assert "Number::operator+: operator requires a non-volatile lvalue receiver" in generated.stderr, generated.stderr
        assert "View::operator[]: borrowed operator result requires" in generated.stderr, generated.stderr
        bridge = Path(generated.stdout.strip())
        run(args.clang, "--driver-mode=g++", "-std=c++17", "-c", "numbers.cpp", "-o", "numbers.o")
        run(compiler, "binding/native.numbers.vyx", "--emit=vyi", "-o", "numbers.vyi")
        run(compiler, "binding/native.numbers.vyx", "--emit=obj", "-o", "binding.o")
        (root / "main.vyx").write_text("""module client;
use native.numbers;
extern "C" { fn drops() -> i32; }
fn main() -> i32 {
    {
        var a = new_Number(7);
        let b = new_Number(5);
        let c = a + b;
        let d = c - 7;
        if (!(d == b) || d != b || !(a > b)) { return 1; }
        if (+a != 9 || a + 5 != 15 || a * 3 != 21 || ~a != -8 || a << 2 != 28) { return 2; }
        if (a(2, true) != 9 || a(2, false) != 5 || a[3] != 13) { return 3; }
        a += b;
        if (!(a == c)) { return 4; }
        a = b;
        if (a(0, true) != 9 || b(0, true) != 5 || drops() != 0) { return 5; }
    }
    if (drops() != 4) { return 6; }
    let adjusted = new_Adjusted(6);
    if (adjusted + 1 != 47 || adjusted << 1 != 12) { return 9; }
    var left = new_Pair();
    var right = new_Pair();
    left += 7; right += 3;
    let sum = left + right;
    let diff = sum - right;
    if (sum() != 30 || diff() != 21 || right() != 9) { return 7; }
    var view = new_View();
    *view = 2;
    view[1] = 40;
    if (*view + view[1] != 42) { return 8; }
    return 42;
}
""", encoding="utf8")
        run(compiler, "main.vyx", "--interface", "numbers.vyi", "--emit=obj", "-o", "main.o")
        run(args.clang, "--driver-mode=g++", "numbers.o", "binding.o", "main.o", bridge,
            compiler.parent / "vyx_runtime.a", "-o", "app.exe")
        run(root / "app.exe", expected=42)
        (root / "bad.vyx").write_text("""module invalid;
use native.numbers;
fn main() -> i32 { let left = new_Number(1); let right = new_Number(2); left += right; return 0; }
""", encoding="utf8")
        rejected = run(compiler, "bad.vyx", "--interface", "numbers.vyi", expected=1)
        assert "mutable" in rejected.stderr, rejected.stderr
        (root / "dangling.vyx").write_text("""module invalid;
use native.numbers;
fn bad() -> &i32 { let view = new_View(); return view[0]; }
""", encoding="utf8")
        rejected = run(compiler, "dangling.vyx", "--interface", "numbers.vyi", expected=1)
        assert "borrow" in rejected.stderr, rejected.stderr


if __name__ == "__main__":
    main()
