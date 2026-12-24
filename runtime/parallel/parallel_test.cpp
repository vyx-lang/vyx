#include "parallel.h"
#include "sync.h"
#include "worker_pool.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <future>
#include <thread>

namespace {
struct trace {
    std::atomic<int> calls[4]{};
    std::atomic<int> completed{0};
    std::atomic<int> active{0};
    std::atomic<int> peak{0};
    int failing = -1;
};

// Two forked jobs, a join, and one dependent. The bounded wait gives another
// worker time to enter without requiring two available hardware threads.
int visit(int id, void* user) {
    auto& seen = *static_cast<trace*>(user);
    ++seen.calls[id];
    int active = ++seen.active;
    int old = seen.peak.load();
    while (old < active && !seen.peak.compare_exchange_weak(old, active)) {}
    int rc = 0;
    if (id < 2) {
        auto until = std::chrono::steady_clock::now() + std::chrono::milliseconds(150);
        while (seen.peak < 2 && std::chrono::steady_clock::now() < until)
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
    } else if ((seen.completed & (id == 2 ? 3 : 4)) != (id == 2 ? 3 : 4)) {
        rc = 9;
    }
    if (id == seen.failing) rc = 42;
    if (rc == 0) seen.completed.fetch_or(1 << id);
    --seen.active;
    return rc;
}

bool check(bool value, const char* label) {
    if (!value) std::fprintf(stderr, "native DAG check failed: %s\n", label);
    return value;
}

bool immediate_waits() {
    auto work = [](int, void* context) -> int {
        ++*static_cast<std::atomic<int>*>(context);
        return 0;
    };
    for (int workers : {1, 2}) {
        for (int trial = 0; trial < 512; ++trial) {
            std::atomic<int> completed{0};
            if (!check(vyx_parallel_run(workers, 2, 0, nullptr, nullptr, work, &completed) == 0 &&
                       completed == 2, "short synchronous graph")) return false;

            void* run = nullptr;
            if (!check(vyx_parallel_submit(workers, 2, 0, nullptr, nullptr, work, &completed, &run) == 0,
                       "short asynchronous submit")) return false;
            const int status = vyx_parallel_wait(run);
            vyx_parallel_release(run);
            if (!check(status == 0 && completed == 4, "immediate asynchronous wait")) return false;
        }
    }
    return true;
}

bool steals_local_work() {
    auto pool = std::make_shared<worker_pool>(2);
    std::atomic<bool> stolen{false};
    std::promise<bool> completed;
    auto result = completed.get_future();
    if (!pool->post([&] {
        const auto producer = std::this_thread::get_id();
        // All child callbacks enter the producer's own queue. At least one
        // must execute before it can advance, on a different native thread.
        if (!pool->post([&, producer] {
            stolen.store(std::this_thread::get_id() != producer, std::memory_order_release);
        })) { completed.set_value(false); return; }
        const auto until = std::chrono::steady_clock::now() + std::chrono::seconds(2);
        while (!stolen.load(std::memory_order_acquire) && std::chrono::steady_clock::now() < until)
            std::this_thread::yield();
        completed.set_value(stolen.load(std::memory_order_acquire));
    })) return false;
    const bool passed = result.get();
    pool->close();
    pool->wait_stopped();
    return check(passed, "work stolen from busy producer");
}

bool cancelled_graph() {
    struct state {
        std::atomic<bool> entered{false}, release{false};
        std::atomic<int> second{0};
    } seen;
    auto visit = [](int id, void* raw) -> int {
        auto& s = *static_cast<state*>(raw);
        if (id == 0) {
            s.entered.store(true, std::memory_order_release);
            while (!s.release.load(std::memory_order_acquire)) std::this_thread::yield();
        } else ++s.second;
        return 0;
    };
    const int from = 0, to = 1;
    void* run = nullptr;
    if (!check(vyx_parallel_submit(1, 2, 1, &from, &to, visit, &seen, &run) == 0,
               "cancel graph submit")) return false;
    const auto until = std::chrono::steady_clock::now() + std::chrono::seconds(2);
    while (!seen.entered.load() && std::chrono::steady_clock::now() < until) std::this_thread::yield();
    const bool entered = seen.entered.load();
    auto first = vyx_parallel_cancel(run);
    auto repeated = vyx_parallel_cancel(run);
    seen.release.store(true, std::memory_order_release);
    const auto status = vyx_parallel_wait(run);
    vyx_parallel_release(run);
    return check(entered && first == 1 && repeated == 0 && status == VYX_PARALLEL_CANCELLED &&
                 seen.second == 0, "cancel running graph and skip future callbacks");
}

bool runs_before_wait() {
    std::atomic<int> completed{0};
    int from = 0, to = 1;
    void* run = nullptr;
    auto work = [](int, void* context) -> int {
        // Waiting for independent nested work also has to make progress.
        auto leaf = [](int, void*) -> int { return 0; };
        if (vyx_parallel_run(1, 1, 0, nullptr, nullptr, leaf, nullptr)) return 9;
        void* nested = nullptr;
        if (vyx_parallel_submit(1, 1, 0, nullptr, nullptr, leaf, nullptr, &nested)) return 9;
        const int status = vyx_parallel_wait(nested);
        vyx_parallel_release(nested);
        if (status) return 9;
        ++*static_cast<std::atomic<int>*>(context);
        return 0;
    };
    if (!check(vyx_parallel_submit(1, 2, 1, &from, &to, work, &completed, &run) == 0,
               "submit")) return false;
    auto until = std::chrono::steady_clock::now() + std::chrono::seconds(3);
    while (completed < 2 && std::chrono::steady_clock::now() < until)
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    const bool ran = completed == 2;
    const int first = vyx_parallel_wait(run);
    const int repeated = vyx_parallel_wait(run);
    vyx_parallel_release(run);
    return check(ran && first == 0 && repeated == first, "background progress and repeatable wait");
}
}

int main() {
    const int from[] = {0, 1, 2};
    const int to[] = {2, 2, 3};
    for (int workers : {1, 2}) {
        trace seen;
        if (!check(vyx_parallel_run(workers, 4, 3, from, to, visit, &seen) == 0, "result")) return 1;
        for (const auto& n : seen.calls)
            if (!check(n == 1, "exactly once")) return 1;
        if (!check(seen.active == 0 && seen.peak == std::min(workers, native_parallelism()),
                   "parallelism")) return 1;
    }
    trace failed;
    failed.failing = 1;
    if (!check(vyx_parallel_run(2, 4, 3, from, to, visit, &failed) == 42, "failure propagation") ||
        !check(failed.active == 0 && failed.calls[2] == 0 && failed.calls[3] == 0, "cancel dependents")) return 1;

    trace invalid;
    const int cycle[] = {1, 0, 3};
    const int duplicate[] = {0, 0};
    const int outside[] = {4};
    if (!check(vyx_parallel_run(2, 4, 3, from, cycle, visit, &invalid) == -1, "cycle") ||
        !check(vyx_parallel_run(2, 4, 2, duplicate, to, visit, &invalid) == -1, "duplicate") ||
        !check(vyx_parallel_run(2, 4, 1, outside, to, visit, &invalid) == -1, "bounds") ||
        !check(vyx_parallel_run(0, 4, 0, nullptr, nullptr, visit, &invalid) == -1, "workers") ||
        !check(vyx_parallel_run(2, 4, 1, nullptr, to, visit, &invalid) == -1, "missing edge array") ||
        !check(vyx_parallel_run(2, 4, 0, nullptr, nullptr, nullptr, &invalid) == -1, "missing callback") ||
        !check(invalid.peak == 0, "validate before callbacks") ||
        !check(vyx_parallel_run(1, 1, 0, nullptr, nullptr,
              [](int, void*) -> int { throw 1; }, nullptr) == -2, "exception boundary") ||
        !check(vyx_parallel_run(1, 0, 0, nullptr, nullptr, nullptr, nullptr) == 0, "empty")) return 1;
    return immediate_waits() && runs_before_wait() && steals_local_work() && cancelled_graph() ? 0 : 1;
}
