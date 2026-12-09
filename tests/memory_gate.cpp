#include "../cmake/project/memory_gate.h"
#include <atomic>
#include <future>

static std::atomic<unsigned> probes{0};
static std::atomic<unsigned> permits{0};
static HostMemory probe() {
    ++probes;
    return {permits.load() * (256ull << 20), 8ull << 30};
}

int main() {
    MemoryGate gate(probe);
    using namespace std::chrono_literals;
    auto first = std::async(std::launch::async, [&] { return gate.enter(); });
    if (first.wait_for(300ms) != std::future_status::timeout || !probes) return 1;
    permits = 1;
    if (!first.get()) return 2;
    auto next = std::async(std::launch::async, [&] { return gate.enter(); });
    if (next.wait_for(300ms) != std::future_status::timeout) return 3;
    gate.finish(true);
    if (!next.get()) return 4;
    gate.finish(false);
    return gate.enter() ? 5 : 0;
}
