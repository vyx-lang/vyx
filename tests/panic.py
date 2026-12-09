"""Link a C caller against the Vyx runtime and check the bootstrap ABI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


CALLER = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>

extern size_t rt_mem_size(int, int);
extern int rt_panic(const void *);
extern void *__vyx_env_alloc(size_t);
extern void __vyx_env_release(void *);

static void *expected;
static int drops;
static void drop(void *env) { if (env == expected) ++drops; }

int main(int argc, char **argv) {
    if (argc > 1 && strcmp(argv[1], "panic") == 0) {
        const struct { uint32_t length; unsigned char bytes[4]; } view =
            {4, {'A', 0, 0xce, 0xbb}};
        return rt_panic(&view);
    }
    if (argc > 1) {
        rt_mem_size(-1, 1);
        return 2;
    }
    if (rt_mem_size(5, 1) != 5 * sizeof(void *) ||
        rt_mem_size(3, 0) != 3 * sizeof(int32_t) || rt_mem_size(0, 0) != 0)
        return 3;
    void (*destroy)(void *) = drop;
    expected = __vyx_env_alloc(sizeof destroy);
    memcpy(expected, &destroy, sizeof destroy);
    __vyx_env_release(NULL);
    __vyx_env_release(expected);
    return drops == 1 ? 0 : 4;
}
"""


def main():
    clang, archive = sys.argv[1:]
    newline = os.linesep.encode()
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        source = directory / "caller.c"
        binary = directory / ("caller.exe" if os.name == "nt" else "caller")
        source.write_text(CALLER, encoding="ascii")
        subprocess.run([clang, source, archive, "-o", binary], check=True)
        for args, code, stderr in (
            ([], 0, b""),
            (["panic"], 1, b"A\x00\xce\xbb" + newline),
            (["negative"], 1, b"bootstrap allocation size overflow" + newline),
        ):
            proc = subprocess.run([binary, *args], capture_output=True)
            assert (proc.returncode, proc.stderr) == (code, stderr), proc


if __name__ == "__main__":
    main()
