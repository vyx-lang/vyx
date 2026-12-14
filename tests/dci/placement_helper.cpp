#include "placement_detail.hpp"

namespace test {
template<class T> static T* create(void* address, int n) {
    void* alias = address;
    return ::new (alias) T(n);
}

Pinned* make_pinned(void* target, int n, bool fail) {
    auto* p = create<Pinned>(target, n);
    if (fail) throw 27;
    return p;
}
}
