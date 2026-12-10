#include <stdarg.h>
#include <stdint.h>

int32_t direct_global = 39;

int32_t direct_variadic(int32_t count, ...) {
    if (count == 0) return direct_global;
    va_list args;
    va_start(args, count);
    int small = va_arg(args, int);
    int flag = va_arg(args, int);
    int marker = va_arg(args, int);
    double number = va_arg(args, double);
    int32_t *pointer = va_arg(args, int32_t *);
    va_end(args);
    return direct_global + small + flag + marker + (int)number + *pointer;
}

extern int32_t vyx_direct_call(void);

int main(void) {
    return vyx_direct_call();
}
