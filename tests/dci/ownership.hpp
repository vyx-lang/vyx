#pragma once
#include <memory>

namespace test {
struct Ticket {
    Ticket();
    explicit Ticket(int n);
    Ticket(const Ticket&) = delete;
    Ticket(Ticket&&) noexcept;
    ~Ticket();
    static Ticket Make(int n);
    static void FailNext();
    static int Live();
    static int Drops();
    static int Moves();
    int Read() const;
    int value;
};

struct Host {
    explicit Host(int n);
    ~Host();
    static std::shared_ptr<Host> Make(int n);
    static int Live();
    static int ReadSaved();
    static void Clear();
    static int Hold(const std::shared_ptr<Host>& peer, int fail);
    static int Consume(std::shared_ptr<Host> peer);
    static int Take(Ticket item, int fail);
    static void Keep(Ticket item);
    static int Release();
    static void Prepare(Ticket& dst, Ticket first, Ticket second);
    static void Give(Ticket& dst);
    static void Pair(int& code, Ticket& dst);
    static int Write(Ticket* dst, int n);
    Ticket Split(Ticket& dst, Ticket item, int& code, std::shared_ptr<Host> peer,
                 std::shared_ptr<Host>& sibling, int mode) const;
    int Read() const;
    int value;
};
}
