#include <stdint.h>

typedef struct { int32_t left, right; } Pair;
typedef struct { double x, y; } Point;
typedef struct { Pair pair; int64_t stamp; int32_t values[4]; } Block;
typedef void (*Release)(void *);

static struct {
    Pair (*run)(Pair, void *);
    void *data;
    Release release;
} pair;
static struct {
    Block (*run)(void *, Block);
    void *data;
    Release release;
} block;
static struct {
    Point (*run)(Point, void *);
    void *data;
    Release release;
} point;

static int32_t dropped[5];
static int32_t unexpected_drop;

void c_userdata_pair(Pair (*run)(Pair, void *), void *data, Release release) {
    pair.run = run;
    pair.data = data;
    pair.release = release;
}

void c_userdata_block(Block (*run)(void *, Block), void *data, Release release) {
    block.run = run;
    block.data = data;
    block.release = release;
}

void c_userdata_point(Point (*run)(Point, void *), void *data, Release release) {
    point.run = run;
    point.data = data;
    point.release = release;
}

void c_userdata_drop(int32_t id) {
    if (id > 0 && id < 5) ++dropped[id];
    else ++unexpected_drop;
}

void vyx_register_userdata(void);
void vyx_cancel_userdata(void);

int main(void) {
    vyx_register_userdata();
    if (dropped[1] || dropped[2] || dropped[3]) return 1;

    Pair a = pair.run((Pair){18, 22}, pair.data);
    Pair b = pair.run((Pair){19, 23}, pair.data);
    if (a.left != 20 || a.right != 22 || b.left != 21 || b.right != 23) return 2;
    Block big = block.run(block.data, (Block){{20, 22}, 38, {3, 7, 11, 15}});
    if (big.pair.left != 20 || big.pair.right != 22 || big.stamp != 42 || big.values[3] != 15) return 3;
    Point floating = point.run((Point){1.25, 2.5}, point.data);
    if (floating.x != 2.5 || floating.y != 2.25) return 4;
    if (dropped[1] || dropped[2] || dropped[3]) return 5;

    block.release(block.data);
    pair.release(pair.data);
    point.release(point.data);
    vyx_cancel_userdata();
    for (int i = 1; i < 5; ++i) {
        if (dropped[i] != 1) return 6;
    }
    return unexpected_drop ? 7 : 42;
}
