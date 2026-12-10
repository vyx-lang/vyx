#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

struct Pair { int32_t left, right; };

int32_t vyx_add(int32_t a, int32_t b);
int32_t vyx_apply(int32_t (*callback)(int32_t), int32_t input);
void vyx_store(int32_t *output, int32_t value);
int32_t vyx_pair(struct Pair *input);
int8_t vyx_signed(int8_t value);
uint16_t vyx_unsigned(uint16_t value);
double vyx_float(double value);
bool vyx_flip(bool value);
size_t vyx_width(size_t value);

static int32_t double_value(int32_t input) { return input * 2; }

int main(void) {
    int32_t result = 0;
    struct Pair pair = {19, 23};
    vyx_store(&result, vyx_pair(&pair));
    if (result != 42 || vyx_add(20, 22) != 42 || vyx_apply(double_value, 21) != 42) return 1;
    if (vyx_signed(-43) != -42 || vyx_unsigned(65533) != 65534 || vyx_width(41) != 42) return 2;
    if (vyx_float(21.0) != 42.0 || !vyx_flip(false) || vyx_flip(true)) return 3;
    return 42;
}
