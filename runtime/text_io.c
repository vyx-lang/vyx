#include <stdio.h>

int rt_print_float(char *dst, double value, int single) {
    return snprintf(dst, 64, single ? "%.9g" : "%.17g", value);
}
