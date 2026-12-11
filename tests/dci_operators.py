"""Link Vyx operator calls with independently compiled C++ implementations."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DCI = (sys.executable, Path(__file__).resolve().parents[1] / "tools" / "dci" / "dci.py")


def scalar_operator_cases():
    declarations = ["struct Bits {", "    int n;", "    explicit Bits(int n) noexcept;",
                    "    int operator+() const noexcept;", "    int operator-() const noexcept;",
                    "    bool operator!() const noexcept;"]
    definitions = ["Bits::Bits(int n) noexcept : n(n) {}", "int Bits::operator+() const noexcept { return n; }",
                   "int Bits::operator-() const noexcept { return -n; }",
                   "bool Bits::operator!() const noexcept { return n == 28; }"]
    checks = ["fn check_scalar_operators() -> bool {", "    let original = new_Bits(28);",
              "    if (!(!original) || -original != -28) { return false; }"]
    for op, rhs, expected in (("+", 5, 33), ("-", 5, 23), ("*", 5, 140), ("/", 5, 5), ("%", 5, 3),
                              ("&", 3, 0), ("|", 3, 31), ("^", 28, 0), ("<<", 2, 112), (">>", 2, 7)):
        declarations.extend([f"    int operator{op}(int rhs) const noexcept;", f"    void operator{op}=(int rhs) noexcept;"])
        definitions.extend([f"int Bits::operator{op}(int rhs) const noexcept {{ return n {op} rhs; }}",
                            f"void Bits::operator{op}=(int rhs) noexcept {{ n {op}= rhs; }}"])
        checks.append(f"    if ((original {op} {rhs}) != {expected}) {{ return false; }}")
        checks.append(f"    {{ var b = new_Bits(28); b {op}= {rhs}; if (+b != {expected}) {{ return false; }} }}")
    for op, rhs in (("==", 28), ("!=", 29), ("<", 29), ("<=", 28), (">", 27), (">=", 28)):
        declarations.append(f"    bool operator{op}(int rhs) const noexcept;")
        definitions.append(f"bool Bits::operator{op}(int rhs) const noexcept {{ return n {op} rhs; }}")
        checks.append(f"    if (!(original {op} {rhs})) {{ return false; }}")
    return "\n".join([*declarations, "};"]), "\n".join(definitions), "\n".join([*checks, "    return true;", "}"])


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

        scalar_header, scalar_impl, scalar_checks = scalar_operator_cases()
        (root / "numbers.hpp").write_text("""#pragma once
#include <cstddef>
#include <compare>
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
    bool operator||(const Number& rhs) const noexcept;
    int operator,(int rhs) const noexcept;
    int operator<=>(const Number& rhs) const noexcept;
    explicit operator bool() const noexcept;
    int* operator&() noexcept;
    int* operator->() noexcept;
    Number& operator++() noexcept;
    Number operator++(int) noexcept;
    Number& operator--() noexcept;
    Number operator--(int) noexcept;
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
struct Indexed {
    int item;
    int extra;
    int& operator[](int index) noexcept;
    int& operator[](int row, int column) noexcept;
    int& operator*() noexcept;
    int operator->*(int arg) const noexcept;
    int operator co_await() const noexcept;
};
struct Partial {
    int value;
    explicit Partial(int n) noexcept;
    std::partial_ordering operator<=>(const Partial& rhs) const noexcept;
};
struct StaticIndexed {
    int unused;
    static int operator[](int index) noexcept;
    static int operator()(int index) noexcept;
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
 "View::operator[](long long) const":{"return":"borrow"},
 "Indexed::operator[](int)":{"return":"borrow","borrow_from":"receiver"},
 "Indexed::operator[](int,int)":{"return":"borrow","borrow_from":"receiver"},
 "Indexed::operator*()":{"return":"borrow","borrow_from":"receiver"},
 "Number::operator&()":{"return":"borrow"},
 "Number::operator->()":{"return":"borrow"},
 "Number::operator++()":{"return":"borrow"},
 "Number::operator--()":{"return":"borrow"}}
dci-ownership-end */
""" + scalar_header + "\n", encoding="utf8")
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
bool Number::operator&&(const Number& rhs) const noexcept { return n < rhs.n; }
bool Number::operator||(const Number& rhs) const noexcept { return n > rhs.n; }
int Number::operator,(int rhs) const noexcept { return n + rhs; }
int Number::operator<=>(const Number& rhs) const noexcept { return n - rhs.n; }
Number::operator bool() const noexcept { return n != 0; }
int* Number::operator&() noexcept { return &n; }
int* Number::operator->() noexcept { return &n; }
Number& Number::operator++() noexcept { ++n; return *this; }
Number Number::operator++(int) noexcept { return Number(n++); }
Number& Number::operator--() noexcept { --n; return *this; }
Number Number::operator--(int) noexcept { return Number(n--); }
Adjusted::Adjusted(int n) noexcept : Number(n) {}
Adjusted::~Adjusted() noexcept = default;
int Adjusted::operator+(int rhs) const & noexcept { return n + rhs + 40; }
int& View::operator[](std::size_t index) noexcept { return data[index]; }
const int& View::operator[](std::size_t index) const noexcept { return data[index]; }
int& View::operator*() noexcept { return data[0]; }
const int& View::operator*() const noexcept { return data[0]; }
const int& View::operator[](long long) const noexcept { static const int outside = 1; return outside; }
int& Indexed::operator[](int) noexcept { return item; }
int& Indexed::operator[](int, int) noexcept { return extra; }
int& Indexed::operator*() noexcept { return item; }
int Indexed::operator->*(int arg) const noexcept { return item + arg; }
int Indexed::operator co_await() const noexcept { return item; }
Partial::Partial(int n) noexcept : value(n) {}
std::partial_ordering Partial::operator<=>(const Partial& rhs) const noexcept {
    if (value < 0 || rhs.value < 0) return std::partial_ordering::unordered;
    return value <=> rhs.value;
}
int StaticIndexed::operator[](int index) noexcept { return index + 40; }
int StaticIndexed::operator()(int index) noexcept { return index * 2; }
namespace metrics {
Pair Pair::operator+(Pair other) const noexcept { return {left + other.left, right + other.right}; }
Pair& Pair::operator+=(int n) noexcept { left += n; right += n * 2; return *this; }
int Pair::operator()() const noexcept { return left + right; }
Pair operator-(Pair left, Pair right) noexcept { return {left.left - right.left, left.right - right.right}; }
}
extern "C" int drops() noexcept { return destroyed; }
""" + scalar_impl + "\n", encoding="utf8")
        adapter = (*DCI, "adapter", "--language", "cpp", "numbers.hpp", "--toolchain", "clang",
                   "--compiler", args.clang, "--extractor", args.clang, "--target", triple,
                   "--boundary", "shared_abi", "--std", "c++23")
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
                        "--class", "metrics::Pair", "--class", "View", "--class", "Indexed", "--class", "StaticIndexed",
                        "--class", "Partial", "--class", "Bits",
                        "--module", "native.numbers", "--output-dir", "binding")
        assert "Number::operator+: operator requires a non-volatile lvalue receiver" in generated.stderr, generated.stderr
        assert "View::operator[]: borrowed operator result requires" in generated.stderr, generated.stderr
        bridge = Path(generated.stdout.strip())
        run(args.clang, "--driver-mode=g++", "-std=c++23", "-c", "numbers.cpp", "-o", "numbers.o")
        run(compiler, "binding/native.numbers.vyx", "--emit=vyi", "-o", "numbers.vyi")
        run(compiler, "binding/native.numbers.vyx", "--emit=obj", "-o", "binding.o")
        (root / "main.vyx").write_text("""module client;
use native.numbers;
extern "C" { fn drops() -> i32; }
fn main() -> i32 {
    if (!check_scalar_operators()) { return 19; }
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
    var indexed = new_Indexed();
    indexed[0] = 40;
    indexed[0] += 2;
    if (*indexed[0] != 42) { return 10; }
    if (*indexed != 42) { return 15; }
    {
        let cell = indexed.index_at_mut(1, 2);
        *cell = 5;
    }
    if (*indexed.index_at(1, 2) != 5) { return 20; }
    if (indexed.member_pointer(1) != 43 || indexed.await_operand() != 42) { return 21; }
    let static_indexed = new_StaticIndexed();
    if (static_indexed[2] != 42 || static_indexed(21) != 42) { return 22; }
    var n = new_Number(4);
    n.pre_increment();
    let previous = n.post_increment();
    let higher = n.post_decrement();
    n.pre_decrement();
    if (previous(0, true) != 5 || higher(0, true) != 6 || n(0, true) != 4) { return 11; }
    if (!n.logical_and(&previous) || !previous.logical_or(&n) || !n.to_bool()) { return 12; }
    if (n.compare_three_way(&higher) != -2 || n.comma(38) != 42) { return 13; }
    if (*(n.address_of() as *i32) != 4 || *(n.arrow() as *i32) != 4) { return 14; }
    let low = new_Partial(2);
    let high = new_Partial(3);
    let missing = new_Partial(-1);
    if (!(low < high && low <= low && high > low && high >= high)) { return 16; }
    if (missing < low || missing <= low || missing > low || missing >= low) { return 17; }
    if (!(match missing.compare_three_way(&low) { case CppOrdering::Unordered => true, default => false, })) {
        return 18;
    }
    return 42;
}
""" + scalar_checks + "\n", encoding="utf8")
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
