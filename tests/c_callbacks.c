#include <stdbool.h>
#include <stdint.h>

typedef struct { int32_t left, right; } Pair;
typedef struct { double x, y; } Point;
#pragma pack(push, 1)
typedef struct { uint8_t tag; int32_t value; } Packed;
#pragma pack(pop)
typedef struct __attribute__((aligned(16))) { int32_t number; } Cell;
typedef struct { uint8_t tag; Cell cells[2]; int32_t tail; } Envelope;
typedef struct { int64_t left, right; } Wide;
typedef struct Loopback Loopback;
struct Loopback { Loopback (*step)(Loopback); int32_t value; };

typedef Pair (*PairCallback)(Pair, int8_t);
typedef Envelope (*EnvelopeCallback)(Envelope);
typedef Point (*PointCallback)(Point);
typedef struct {
    PairCallback pair;
    Point (*point)(Point);
    Packed (*packed)(Packed);
    EnvelopeCallback envelope;
    int64_t (*pressure)(int64_t, int64_t, int64_t, int64_t, int64_t, Wide);
    Pair (*origin)(void);
    void (*sink)(Pair, int32_t *);
    bool (*matches)(Pair, bool);
    Loopback (*loopback)(Loopback);
} Callbacks;

static Pair c_pair(Pair value, int8_t delta) { value.left += delta; return value; }
PairCallback c_pair_callback(void) { return c_pair; }
int32_t c_apply_pair(PairCallback callback) {
    Pair result = callback((Pair){23, 22}, -3);
    return result.left == 20 && result.right == 22 ? 42 : 1;
}
static EnvelopeCallback saved_envelope;
void c_save_envelope(EnvelopeCallback callback) { saved_envelope = callback; }
int32_t c_apply_scalar(int16_t (*callback)(int8_t)) {
    return callback(-2) == 42 && callback(3) == 37 ? 42 : 1;
}
static Point c_point(Point value) { return (Point){value.y, value.x}; }
static Packed c_packed(Packed value) { ++value.value; return value; }
static Envelope c_envelope(Envelope value) { ++value.tail; return value; }
static int64_t c_pressure(int64_t a, int64_t b, int64_t c, int64_t d, int64_t e, Wide value) {
    return a + b + c + d + e + value.left + value.right;
}
static Pair c_origin(void) { return (Pair){20, 22}; }
static void c_sink(Pair value, int32_t *out) { *out = value.left + value.right; }
static bool c_matches(Pair value, bool expected) { return (value.left + value.right == 42) == expected; }
static Loopback c_loopback(Loopback value) { ++value.value; return value; }

PairCallback vyx_pair_callback(void);
int32_t vyx_check_c_lambdas(void);
int32_t vyx_check_scalar_lambda(void);
PointCallback vyx_point_lambda(void);
void vyx_fill_callbacks(Callbacks *);
int32_t vyx_invoke_callbacks(Callbacks *);

int main(void) {
    Callbacks vyx;
    vyx_fill_callbacks(&vyx);
    Pair origin = vyx.origin();
    Pair pair = vyx.pair((Pair){23, origin.right}, -3);
    if (origin.left != 20 || pair.left != 20 || pair.right != 22) return 1;
    if (vyx_pair_callback() != vyx.pair) return 2;
    Point point = vyx.point((Point){1.25, 2.5});
    if (point.x != 2.5 || point.y != 1.25) return 3;
    Packed packed = vyx.packed((Packed){9, 41});
    if (packed.tag != 9 || packed.value != 42) return 4;
    Envelope env = vyx.envelope((Envelope){11, {{20}, {22}}, 41});
    if (env.tag != 11 || env.cells[0].number != 20 || env.cells[1].number != 22 || env.tail != 42) return 5;
    if (vyx.pressure(1, 2, 3, 4, 5, (Wide){7, 20}) != 42) return 6;
    if (!vyx.matches(pair, true) || vyx.matches(pair, false)) return 7;
    Loopback loopback = vyx.loopback((Loopback){vyx.loopback, 40});
    if (loopback.step != vyx.loopback || loopback.step(loopback).value != 42) return 8;
    int32_t out = 0;
    vyx.sink(pair, &out);
    if (out != 42) return 9;

    if (vyx_check_c_lambdas() != 42 || !saved_envelope) return 20;
    Envelope saved = saved_envelope((Envelope){11, {{20}, {22}}, 40});
    if (saved.tag != 11 || saved.cells[0].number != 20 || saved.cells[1].number != 22 || saved.tail != 42) return 21;
    Point swapped = vyx_point_lambda()((Point){1.25, 2.5});
    if (swapped.x != 2.5 || swapped.y != 1.25 || vyx_check_scalar_lambda() != 42) return 22;

    Callbacks native = {c_pair, c_point, c_packed, c_envelope, c_pressure,
                        c_origin, c_sink, c_matches, c_loopback};
    return vyx_invoke_callbacks(&native);
}
