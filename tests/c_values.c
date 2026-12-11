#include <stdbool.h>
#include <stdint.h>

typedef struct { int32_t left, right; } Pair;
typedef struct { bool valid; uint8_t bits; } Flags;
typedef struct { double x, y; } Point;
typedef struct { int64_t id; Pair pair; double scale; uint16_t samples[3]; } Batch;
#pragma pack(push, 1)
typedef struct { uint8_t tag; int32_t value; uint16_t end; } Packed;
#pragma pack(pop)
typedef struct __attribute__((aligned(32))) { int64_t first; Pair pair; } Aligned;
typedef struct { int64_t left, right; } Wide;
typedef struct __attribute__((aligned(16))) { int32_t number; } Cell;
typedef struct { uint8_t tag; Cell cells[2]; int32_t tail; } Envelope;
typedef struct { float x, y, z; } Float3;
typedef struct { double real; int32_t tag; } Mixed;

Pair c_pair(Pair pair, int8_t delta) { pair.left += delta; return pair; }
bool c_flags(Flags value, bool expected) { return value.valid == expected && value.bits == 250; }
Point c_point(Point point) { return (Point){point.y, point.x}; }
Batch c_batch(Batch input, Pair replacement) { input.pair = replacement; return input; }
Packed c_packed(Packed value) { ++value.value; return value; }
Aligned c_aligned(Aligned value) { ++value.first; return value; }
int64_t c_pressure(int64_t a, int64_t b, int64_t c, int64_t d, int64_t e, Wide value) {
    return a + b + c + d + e + value.left + value.right;
}
void c_sink(Pair value, int32_t *out) { *out = value.left + value.right; }
Pair c_origin(void) { return (Pair){20, 22}; }
Envelope c_envelope(Envelope value) { ++value.tail; return value; }
Float3 c_float3(Float3 value) { return (Float3){value.z, value.x, value.y}; }
Mixed c_gp_rollback(int64_t a, int64_t b, int64_t c, int64_t d, int64_t e, int64_t f,
                    Mixed value, double tail) {
    return (Mixed){value.real + tail, value.tag + (int32_t)(a + b + c + d + e + f)};
}
Mixed c_sse_rollback(double a, double b, double c, double d, double e, double f, double g, double h,
                     Mixed value, int32_t tail) {
    return (Mixed){value.real + a + b + c + d + e + f + g + h, value.tag + tail};
}
Batch c_hidden_result(int64_t a, int64_t b, int64_t c, int64_t d, Wide input, int64_t tail) {
    return (Batch){a + b + c + d + tail, {(int32_t)input.left, (int32_t)input.right}, 3.25, {3, 7, 11}};
}

typedef Pair (*PairCallback)(Pair, int8_t);
PairCallback vyx_bound_c_pair(void);
Pair vyx_pair(Pair, int8_t);
bool vyx_flags(Flags, bool);
Point vyx_point(Point);
Batch vyx_batch(Batch, Pair);
Packed vyx_packed(Packed);
Aligned vyx_aligned(Aligned);
int64_t vyx_pressure(int64_t, int64_t, int64_t, int64_t, int64_t, Wide);
void vyx_sink(Pair, int32_t *);
Pair vyx_origin(void);
Envelope vyx_envelope(Envelope);
Float3 vyx_float3(Float3);
Mixed vyx_gp_rollback(int64_t, int64_t, int64_t, int64_t, int64_t, int64_t, Mixed, double);
Mixed vyx_sse_rollback(double, double, double, double, double, double, double, double, Mixed, int32_t);
Batch vyx_hidden_result(int64_t, int64_t, int64_t, int64_t, Wide, int64_t);
int32_t vyx_check_c_values(void);

int main(void) {
    Pair a = vyx_origin();
    Pair p = vyx_pair((Pair){23, a.right}, -3);
    Flags flags = {true, 250};
    Point point = vyx_point((Point){2.5, 1.25});
    Batch batch = vyx_batch((Batch){12, {0, 0}, 3.25, {3, 7, 11}}, p);
    Packed packed = vyx_packed((Packed){9, 41, 65000});
    Aligned aligned = vyx_aligned((Aligned){41, p});
    Envelope envelope = vyx_envelope((Envelope){11, {{20}, {22}}, 41});
    int32_t out = 0;
    vyx_sink(p, &out);
    if (a.left != 20 || out != 42 || p.left != 20 || p.right != 22) return 1;
    if (vyx_bound_c_pair() != c_pair) return 9;
    if (!vyx_flags(flags, true) || vyx_flags(flags, false)) return 8;
    if (point.x != 1.25 || point.y != 2.5) return 2;
    if (batch.id != 12 || batch.scale != 3.25 || batch.samples[2] != 11 || batch.pair.left != 20) return 3;
    if (packed.tag != 9 || packed.value != 42 || packed.end != 65000) return 4;
    if (aligned.first != 42 || aligned.pair.right != 22) return 5;
    if (vyx_pressure(1, 2, 3, 4, 5, (Wide){7, 20}) != 42) return 6;
    if (envelope.tag != 11 || envelope.cells[0].number != 20 || envelope.cells[1].number != 22 || envelope.tail != 42) return 7;
    Float3 rotated = vyx_float3((Float3){1.25f, 2.5f, 3.75f});
    if (rotated.x != 3.75f || rotated.y != 1.25f || rotated.z != 2.5f) return 10;
    Mixed gp = vyx_gp_rollback(1, 2, 3, 4, 5, 6, (Mixed){1.25, 21}, 2.5);
    if (gp.real != 3.75 || gp.tag != 42) return 11;
    Mixed fp = vyx_sse_rollback(1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, (Mixed){1.25, 20}, 22);
    if (fp.real != 37.25 || fp.tag != 42) return 12;
    Batch hidden = vyx_hidden_result(1, 2, 3, 4, (Wide){20, 22}, 32);
    if (hidden.id != 42 || hidden.pair.left != 20 || hidden.pair.right != 22 || hidden.samples[2] != 11) return 13;
    return vyx_check_c_values();
}
