#include "placement_detail.hpp"

namespace test {
int Host::Place(Pinned* first, void* second, Pinned* third, int mode) {
    if (mode == 1) throw 21;
    if (mode == 7) {
        void* slots[] = {second, first};
        for (int i = 0; i < 2; ++i) {
            make_pinned(slots[i], 11 - i, i == 1);
        }
    }
    if (mode == 8) PIN_PAIR(first, third);
    if (mode == 10) {
        alignas(Pinned) unsigned char scratch[sizeof(Pinned)];
        auto* other = make_pinned(scratch, 19, false);
        other->~Pinned();
        throw 30;
    }
    if (mode == 11) {
        place_in_header(third, 12);
        place_in_header(first, 10);
        throw 31;
    }
    if (mode == 12) {
        PIN_AT(second, PIN_AT(first, 10)->Read() + 1);
        throw 32;
    }
    auto* alias = third;
    void* target = alias;
    ::new (target) Pinned(12);
    if (mode == 2) throw 22;
    auto* b = make_pinned(second, mode == 3 ? -1 : 11, false);
    if (mode == 4) throw 23;
    if (mode != 5) PIN_AT(first, mode == 9 ? -1 : 10);
    if (mode == 6) throw 24;
    return b->Read() - 2;
}

void Host::PlaceTicket(void* dst, int n) {
    ::new (dst) Ticket(n);
}
}
