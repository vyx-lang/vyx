int combine(int, int);
int shared(int const&, int const&);
int indirect(int*, int*);
template<class T> T identity(T);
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
struct VirtualLeft {
    int left, limit;
    virtual int read() const;
};
struct VirtualRight {
    int right, limit;
    virtual int total() const;
};
struct VirtualPair : VirtualLeft, VirtualRight {
    int bias;
    int total() const override;
};
struct ExternalPair : VirtualLeft, VirtualRight {
    int total() const override { return left + right; }
};
int virtual_total(const VirtualRight&);
__SIZE_TYPE__ virtual_layout();
int virtual_defaults();

extern "C" int abi_check() {
    VirtualPair compiled;
    compiled.right = 40;
    compiled.bias = 2;
    ExternalPair foreign;
    foreign.left = 10;
    foreign.right = 32;
    if (virtual_layout() != sizeof(VirtualPair) || virtual_defaults() != 42) return 7;
    if (virtual_total(compiled) != 42 || virtual_total(foreign) != 42) return 8;
    if (nested_sum({19}, {23}) != 42) return 6;
    if (NativeMeter{40}.read() + NativeMeter::bias() != 42) return 5;
    if (read_packet(Packet<>{7}) + read_pair_packet(Packet<bool, int>{35}) != 42) return 2;
    if (pack_total() != 0 || pack_total(12, 30) != 42) return 3;
    int a = 19, b = 23;
    if (combine(a, b) != 42 || shared(a, b) != 42 || indirect(&a, &b) != 42) return 1;
    Accumulator x{18, 22}; x.add(2);
    if (identity(x.total()) != 42) return 4;
    return static_cast<Accumulator&&>(x).finish();
}
