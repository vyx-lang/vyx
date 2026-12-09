#pragma once

#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <mutex>

struct HostMemory {
    std::uint64_t available;
    std::uint64_t total;
};

// Reserve headroom before launching children. A burst of workers can all
// observe the same free pages before the first child has started allocating.
class MemoryGate {
public:
    using Probe = HostMemory (*)();
    explicit MemoryGate(Probe probe) : probe_(probe) {}

    bool enter() {
        std::unique_lock<std::mutex> lock(mutex_);
        while (!failed_) {
            const auto memory = probe_();
            const auto allowance = std::min<std::uint64_t>(256ull << 20, memory.total / 8);
            if (!allowance || memory.available / allowance > running_) {
                ++running_;
                return true;
            }
            changed_.wait_for(lock, std::chrono::milliseconds(250));
        }
        return false;
    }

    void finish(bool success) {
        std::lock_guard<std::mutex> lock(mutex_);
        --running_;
        if (!success) failed_ = true;
        changed_.notify_all();
    }

private:
    Probe probe_;
    std::mutex mutex_;
    std::condition_variable changed_;
    std::uint64_t running_ = 0;
    bool failed_ = false;
};
