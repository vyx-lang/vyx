/* Adapt process arguments and string literals to the frozen seed's i32 ABI. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

extern int boot_emit(void);
extern int rt_vec(void);
extern int rt_push(int, int);

static const char *const literals[] = {
#include "literals.inc"
};
static int cached[sizeof literals / sizeof literals[0]];
static char **arguments;

static int bytes(const char *text) {
    int buffer = rt_vec();
    while (*text) rt_push(buffer, (unsigned char)*text++);
    return buffer;
}

int boot_literal(int index) {
    if ((unsigned)index >= sizeof cached / sizeof cached[0]) {
        fputs("invalid bridge literal\n", stderr);
        exit(1);
    }
    if (!cached[index]) cached[index] = bytes(literals[index]);
    return cached[index];
}

int boot_path(int index) {
    if (index != 1 && index != 2) exit(1);
    return bytes(arguments[index]);
}

int main(int argc, char **argv) {
    if (argc != 3) {
        fputs("usage: handoff SOURCE OUTPUT.mlir\n", stderr);
        return 1;
    }
    arguments = argv;
    return boot_emit();
}
