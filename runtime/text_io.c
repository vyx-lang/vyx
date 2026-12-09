#include <stdio.h>

/* Vyx calls fixed-signature C FFI; libc's snprintf is variadic. */
int rt_snprintf_general(char *dst, size_t size, int precision, double value) {
    return snprintf(dst, size, "%.*g", precision, value);
}
