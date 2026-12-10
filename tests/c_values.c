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
    return vyx_check_c_values();
}
