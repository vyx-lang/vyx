int combine(int, int);
int shared(int const&, int const&);
int indirect(int*, int*);
template<class T> T identity(T);
template<int N> int padded_extent(int const (&)[N + 1]);
template<class... Ts> int pack_total(Ts...);
struct Accumulator {
    int first;
    int second;
    void add(int n);
    int total() const;
    int finish() &&;
};
template<class... Ts> struct Packet { int value; };
int read_packet(Packet<> const&);
int read_pair_packet(Packet<bool, int> const&);
class NativeMeter {
public:
    int value;
    int read() const;
    static int bias();
};
template<class T> struct NativeFamily { template<class U> struct Part { U value; }; };
int nested_sum(NativeFamily<int>::Part<int> const&, NativeFamily<bool>::Part<int> const&);
using CCallback = int (*)(int);
int callbacks(CCallback, CCallback);
static int twice(int x) { return x * 2; }
extern "C" int c_apply(CCallback cb, int value) { return cb(value); }
extern "C" CCallback c_callback() { return twice; }
#pragma pack(push, 2)
struct WireHeader { unsigned char tag; int value; };
#pragma pack(pop)
struct alignas(32) AlignedWire { WireHeader first; int tail; };
static_assert(sizeof(WireHeader) == 6 && sizeof(AlignedWire) == 32);
extern "C" int check_wire_layout(AlignedWire *p) {
    if ((reinterpret_cast<__UINTPTR_TYPE__>(p) % alignof(AlignedWire)) != 0) return 1;
    if (p->first.tag != 7 || p->first.value != 41 || p->tail != 33) return 2;
    p->first.value += 1;
    return 0;
}
int test_wire_layout();
extern "C" int abi_check() {
    if (test_wire_layout() != 42) return 9;
    if (callbacks(twice, twice) != 13) return 8;
    if (nested_sum({19}, {23}) != 42) return 6;
    if (NativeMeter{40}.read() + NativeMeter::bias() != 42) return 5;
    if (read_packet(Packet<>{7}) + read_pair_packet(Packet<bool, int>{35}) != 42) return 2;
    if (pack_total() != 0 || pack_total(12, 30) != 42) return 3;
    int slots[4]{};
    if (padded_extent<3>(slots) != 3) return 7;
    int a = 19, b = 23;
    if (combine(a, b) != 42 || shared(a, b) != 42 || indirect(&a, &b) != 42) return 1;
    Accumulator x{18, 22}; x.add(2);
    if (identity(x.total()) != 42) return 4;
    return static_cast<Accumulator&&>(x).finish();
}
