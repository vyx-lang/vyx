#include "ownership.hpp"
#include <cstdint>
#include <type_traits>
#include <utility>

namespace test {
static int tickets, drops, moves, hosts;
static bool fail_next;
static std::shared_ptr<Host> saved;
static std::unique_ptr<Ticket> kept;

Ticket::Ticket() : value(0) {
    if (std::exchange(fail_next, false)) throw 1;
    ++tickets;
}
Ticket::Ticket(int n) : value(n) { ++tickets; }
Ticket::Ticket(Ticket&& other) noexcept : value(std::exchange(other.value, 0)) {
    ++tickets;
    ++moves;
}
Ticket::~Ticket() {
    --tickets;
    if (value) ++drops;
}
Ticket Ticket::Make(int n) { return Ticket(n); }
void Ticket::FailNext() { fail_next = true; }
int Ticket::Live() { return tickets; }
int Ticket::Drops() { return drops; }
int Ticket::Moves() { return moves; }
int Ticket::Read() const { return value; }

static_assert(!std::is_default_constructible_v<Parcel> && !std::is_copy_constructible_v<Parcel>);
static_assert(std::is_move_constructible_v<Parcel> && !std::is_move_assignable_v<Parcel>);
static int made, relocated, destroyed, released;
Parcel::Parcel(int n) : payload(std::make_unique<int>(n)) {
    if (n < 0) throw 6;
    ++made;
}
Parcel::Parcel(Parcel&& other) {
    // Fail while moving the second completed output into its final allocation.
    if (other.Read() == 99) throw 7;
    payload = std::move(other.payload);
    ++relocated;
    ++made;
}
Parcel::~Parcel() {
    ++destroyed;
    if (payload) ++released;
}
int Parcel::Read() const {
    if (!payload || reinterpret_cast<std::uintptr_t>(this) % alignof(Parcel)) throw 8;
    return *payload;
}
void Parcel::Reset() {
    if (made != destroyed || made - relocated != released) throw 9;
    made = relocated = destroyed = released = 0;
}
int Parcel::Made() { return made; }
int Parcel::Moves() { return relocated; }
int Parcel::Destroyed() { return destroyed; }
int Parcel::Released() { return released; }

Host::Host(int n) : value(n) { ++hosts; }
Host::~Host() { --hosts; }
std::shared_ptr<Host> Host::Make(int n) { return std::make_shared<Host>(n); }
int Host::Live() { return hosts; }
int Host::ReadSaved() { return saved ? saved->Read() : -1; }
void Host::Clear() { saved.reset(); }
int Host::Hold(const std::shared_ptr<Host>& peer, int fail) {
    if (peer.use_count() != 2) return -1;
    if (fail) throw 2;
    saved = peer;
    return peer->Read();
}
int Host::Consume(std::shared_ptr<Host> peer) {
    return peer.use_count() == 1 ? peer->Read() : -1;
}
int Host::Take(Ticket item, int fail) {
    if (fail) throw 3;
    return item.Read();
}
void Host::Keep(Ticket item) { kept = std::make_unique<Ticket>(std::move(item)); }
int Host::Release() {
    auto released = std::move(kept);
    return released ? released->Read() : -1;
}
void Host::Prepare(Ticket& dst, Ticket first, Ticket second) {
    dst.value = first.Read() + second.Read();
}
void Host::Give(Ticket& dst) { dst.value = 42; }
void Host::Pair(int& code, Ticket& dst) { code = 41; dst.value = 1; }
int Host::Write(Ticket* dst, int n) { dst->value = n; return 2; }
int Host::Pack(std::optional<Parcel>& first, std::optional<Parcel>& second,
               std::optional<Parcel>& third, int mode) {
    if (first || second || third) throw 10;
    first.emplace(10);
    if (mode == 1) throw 11;
    // Mode 2 fails inside the second constructor. Mode 4 fails after Pack returns.
    second.emplace(mode == 2 ? -1 : mode == 4 ? 99 : 11);
    if (mode == 5) throw 12;
    if (mode != 3) third.emplace(12);
    return 9;
}
void Host::Seed(Parcel& first, Parcel* second, int n) {
    if (first.Read() != n || second->Read() != 21 - n) throw 13;
    *first.payload += 21;
}
Ticket Host::Split(Ticket& dst, Ticket item, int& code, std::shared_ptr<Host> peer,
                   std::shared_ptr<Host>& sibling, int mode) const {
    dst.value = item.Read() + 1;
    if (mode == 1) throw 4;
    code = value + peer->Read();
    if (mode != 2) sibling = Make(42);
    if (mode == 3) throw 5;
    return item;
}
int Host::Read() const { return value; }
}
