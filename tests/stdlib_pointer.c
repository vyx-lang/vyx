#include <stddef.h>
#include <stdint.h>

int pointer_test_aligned(const void *address, size_t alignment) {
    return (uintptr_t)address % alignment == 0;
}
