#include <stdarg.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>

struct SpanCheck { const uint8_t *bytes; size_t expected; };

int32_t direct_span(int32_t prefix, const uint8_t *text, size_t length, int32_t tail) {
    static const uint8_t expected[] = {0xe7, 0x95, 0x8c, 0, '!'};
    if (!text || length != sizeof(expected) || memcmp(text, expected, length)) return -1;
    return prefix + tail;
}

int32_t direct_span_record(const uint8_t *text, size_t length, struct SpanCheck check) {
    return text == check.bytes && length == check.expected ? 42 : -1;
}

int32_t direct_span_variadic(const uint8_t *text, size_t length, ...) {
    va_list args;
    va_start(args, length);
    int prefix = va_arg(args, int);
    int tail = va_arg(args, int);
    va_end(args);
    return direct_span(prefix, text, length, tail);
}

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
