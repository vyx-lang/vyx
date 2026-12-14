#include "ownership.hpp"
#include <new>

namespace test {
int Host::Place(Pinned* first, void* second, Pinned* third, int mode) {
    if (mode == 1) throw 21;
    ::new (third) Pinned(12);
    if (mode == 2) throw 22;
    auto* b = new (second) Pinned(mode == 3 ? -1 : 11);
    if (mode == 4) throw 23;
    if (mode != 5) ::new (static_cast<void*>(first)) Pinned(10);
    if (mode == 6) throw 24;
    return b->Read() - 2;
}

void Host::PlaceTicket(void* dst, int n) {
    ::new (dst) Ticket(n);
}
}
