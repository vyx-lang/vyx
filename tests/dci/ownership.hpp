#pragma once
#include <memory>
#include <optional>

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

struct alignas(64) Parcel {
    Parcel() = delete;
    explicit Parcel(int n);
    Parcel(const Parcel&) = delete;
    Parcel& operator=(const Parcel&) = delete;
    Parcel(Parcel&& other);
    Parcel& operator=(Parcel&&) = delete;
    ~Parcel();
    int Read() const;
    static void Reset();
    static int Made();
    static int Moves();
    static int Destroyed();
    static int Released();
    std::unique_ptr<int> payload;
};

struct alignas(128) Pinned {
    Pinned() = delete;
    explicit Pinned(int n);
    Pinned(const Pinned&) = delete;
    Pinned(Pinned&&) = delete;
    Pinned& operator=(const Pinned&) = delete;
    Pinned& operator=(Pinned&&) = delete;
    ~Pinned();
    int Read() const;
    static void Reset();
    static int Made();
    static int Destroyed();
    static int Order();
    const Pinned* const original;
    std::unique_ptr<int> payload;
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
    static int Pack(std::optional<Parcel>& first, std::optional<Parcel>& second,
                    std::optional<Parcel>& third, int mode);
    static void Seed(Parcel& first, Parcel* second, int n);
    static Pinned Pin(std::optional<Pinned>& first, std::optional<Pinned>& second,
                      std::optional<Pinned>& third, int mode);
    static int Place(Pinned* first, void* second, Pinned* third, int mode);
    static void Report(Pinned* first, void* second, bool& a, bool& b, int mode);
    static void PlaceOne(void* dst, int n);
    static void PlaceTicket(void* dst, int n);
    static void Init(Pinned& item, int n);
    static int Finish(Pinned&& item);
    Ticket Split(Ticket& dst, Ticket item, int& code, std::shared_ptr<Host> peer,
                 std::shared_ptr<Host>& sibling, int mode) const;
    int Read() const;
    int value;
};
}
