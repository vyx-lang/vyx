"""Generate equivalent, single-file Vyx, C++ and Rust compilation workloads."""

from pathlib import Path


def generate(folder: Path, count: int) -> bytes:
    """Write scale.{vyx,cpp,rs}, returning the expected stdout for a seed byte of 71."""
    if count < 1:
        raise ValueError("count must be positive")
    folder.mkdir(parents=True, exist_ok=True)
    vyx = ['extern "C" { fn getchar() -> i32; fn putchar(c: i32) -> i32; }']
    cpp = ['extern "C" int getchar();', 'extern "C" int putchar(int);']
    rust = ['unsafe extern "C" { fn getchar() -> i32; fn putchar(c: i32) -> i32; }']
    reference = 71

    for index in range(count):
        multiplier = 17 + (index * 13) % 235
        offset = 1 + (index * 997) % 65519
        # With byte input every intermediate fits in a signed 32-bit integer.
        expression = f"(x * {multiplier} + {offset}) % 65521"
        cutoff = 8192 + (index * 131) % 49152
        left = f"(y * 3 + {multiplier}) % 65521"
        right = f"(y + {offset}) % 65521"
        vyx.append(f"fn step_{index}(x: i32) -> i32 {{\n"
                   f"    let y = {expression};\n"
                   f"    if (y < {cutoff}) {{ return {left}; }}\n"
                   f"    return {right};\n}}")
        cpp.append(f"static int step_{index}(int x) {{\n"
                   f"    int y = {expression};\n"
                   f"    if (y < {cutoff}) {{ return {left}; }}\n"
                   f"    return {right};\n}}")
        rust.append(f"fn step_{index}(x: i32) -> i32 {{\n"
                    f"    let y = {expression};\n"
                    f"    if y < {cutoff} {{ return {left}; }}\n"
                    f"    {right}\n}}")

        value = (reference * multiplier + offset) % 65521
        reference = ((value * 3 + multiplier) if value < cutoff else (value + offset)) % 65521

    vyx.extend(["fn main() -> i32 {", "    var x = getchar();"])
    cpp.extend(["int main() {", "    int x = getchar();"])
    rust.extend(["fn main() {", "    let mut x = unsafe { getchar() };"])
    for index in range(count):
        call = f"    x = step_{index}(x);"
        for lines in (vyx, cpp, rust):
            lines.append(call)

    for divisor in (4096, 256, 16, 1):
        digit = f"(x / {divisor}) % 16"
        vyx.append(f"    {{ let d = {digit}; if (d < 10) {{ putchar(48 + d); }} else {{ putchar(55 + d); }} }}")
        cpp.append(f"    {{ int d = {digit}; putchar(d < 10 ? 48 + d : 55 + d); }}")
        rust.append(f"    {{ let d = {digit}; unsafe {{ putchar(if d < 10 {{ 48 + d }} else {{ 55 + d }}); }} }}")
    vyx.extend(["    return 0;", "}"])
    cpp.extend(["    return 0;", "}"])
    rust.append("}")
    for extension, lines in (("vyx", vyx), ("cpp", cpp), ("rs", rust)):
        (folder / f"scale.{extension}").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"{reference:04X}".encode("ascii")
