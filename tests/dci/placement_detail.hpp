#pragma once
#include "ownership.hpp"
#include <new>

#define PIN_AT(slot, value) (::new (static_cast<void*>(slot)) test::Pinned(value))
#define PIN_PAIR(left, right) do { \
    PIN_AT(left, 10); PIN_AT(right, 12); throw 28; \
} while (false)

namespace test {
Pinned* make_pinned(void* target, int n, bool fail);

inline void place_in_header(void* target, int n) {
    std::construct_at(static_cast<Pinned*>(target), n);
}
}
