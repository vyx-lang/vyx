#include "parallel.h"
#include "completion.h"
#include "worker_pool.h"

#include <algorithm>
#include <atomic>
#include <cstdlib>
#include <future>
#include <limits>
#include <memory>
#include <utility>
#include <vector>

namespace {
bool validate(std::vector<std::vector<int>>& outgoing, std::vector<int> incoming,
              std::vector<int>& roots) {
    for (auto& row : outgoing) {
        std::sort(row.begin(), row.end());
        if (std::adjacent_find(row.begin(), row.end()) != row.end()) return false;
    }
    for (int i = 0; i < static_cast<int>(incoming.size()); ++i)
        if (incoming[i] == 0) roots.push_back(i);
    auto ready = roots;
    for (std::size_t i = 0; i < ready.size(); ++i)
        for (int next : outgoing[ready[i]])
            if (--incoming[next] == 0) ready.push_back(next);
    return ready.size() == incoming.size();
}

struct run_state;
thread_local run_state* current_graph = nullptr;

struct run_state : std::enable_shared_from_this<run_state> {
    std::shared_ptr<worker_pool> pool;
    std::vector<std::vector<int>> outgoing;
    std::vector<int> incoming;
    vyx_parallel_callback callback;
    void* context;
    std::mutex lock;
    std::size_t outstanding = 0;
    int status = 0;
    bool terminal = false;
    std::promise<int> completion;
    completion_signal signal;
    std::shared_future<int> result{completion.get_future()};

    run_state(int workers, std::vector<std::vector<int>>&& edges,
              std::vector<int>&& degrees, vyx_parallel_callback entry, void* data)
        : pool(std::make_shared<worker_pool>(workers)), outgoing(std::move(edges)),
          incoming(std::move(degrees)), callback(entry), context(data) {}

    // The graph lock serializes ready transitions and preserves the release/
    // acquire hand-off between a predecessor and every successor.
    void schedule(int id) {
        if (status) return;
        try {
            if (pool->post([self = shared_from_this(), id] { self->perform(id); })) {
                ++outstanding;
                return;
            }
        } catch (...) {}
        status = VYX_PARALLEL_RUNTIME_ERROR;
    }

    bool done() {
        if (outstanding) return false;
        terminal = true;
        return true;
    }

    void publish() {
        pool->close();
        // terminal and status are immutable from this point. Do not hold
        // the graph lock while acquiring the completion-signal lock.
        signal.finish([&] { completion.set_value(status); });
    }

    void start(const std::vector<int>& roots) {
        bool complete;
        {
            std::lock_guard guard(lock);
            for (auto root : roots) schedule(root);
            complete = done();
        }
        if (complete) publish();
    }

    void perform(int id) {
        bool run;
        {
            std::lock_guard guard(lock);
            run = status == 0;
        }
        int code = 0;
        if (run) {
            auto* previous = current_graph;
            current_graph = this;
            try {
                code = callback(id, context);
                if (code < 0) code = VYX_PARALLEL_RUNTIME_ERROR;
            } catch (...) { code = VYX_PARALLEL_RUNTIME_ERROR; }
            current_graph = previous;
        }
        bool complete;
        {
            std::lock_guard guard(lock);
            if (code && !status) status = code;
            if (!status) {
                for (int next : outgoing[id])
                    if (--incoming[next] == 0) schedule(next);
            }
            --outstanding;
            complete = done();
        }
        if (complete) publish();
    }

    bool cancelled() { std::lock_guard guard(lock); return status == VYX_PARALLEL_CANCELLED; }

    bool cancel() {
        return signal.cancel([&] {
            std::lock_guard guard(lock);
            if (terminal || status) return false;
            status = VYX_PARALLEL_CANCELLED;
            return true;
        });
    }

    int wait() {
        const int value = result.get();
        pool->wait_stopped();
        return value;
    }
};
using run_handle = std::shared_ptr<run_state>;

int prepare(int workers, int count, int edges, const int* predecessors, const int* successors,
            vyx_parallel_callback callback, void* context, run_handle& run) {
    if (workers < 1 || count < 0 || edges < 0 || (count && !callback) ||
        (edges && (!predecessors || !successors))) return VYX_PARALLEL_INVALID_GRAPH;
    try {
        std::vector<std::vector<int>> outgoing(count);
        std::vector<int> incoming(count), roots;
        for (int i = 0; i < edges; ++i) {
            int from = predecessors[i], to = successors[i];
            if (from < 0 || from >= count || to < 0 || to >= count)
                return VYX_PARALLEL_INVALID_GRAPH;
            outgoing[from].push_back(to);
            ++incoming[to];
        }
        if (!validate(outgoing, incoming, roots)) return VYX_PARALLEL_INVALID_GRAPH;
        if (!count) return 0;
        run = std::make_shared<run_state>(std::min({workers, count, native_parallelism()}),
            std::move(outgoing), std::move(incoming), callback, context);
        run->start(roots);
        return 0;
    } catch (...) { return VYX_PARALLEL_RUNTIME_ERROR; }
}
}

int vyx_parallel_submit(int workers, int count, int edges,
                        const int* predecessors, const int* successors,
                        vyx_parallel_callback callback, void* context, void** handle) {
    if (!handle) return VYX_PARALLEL_INVALID_GRAPH;
    *handle = nullptr;
    try {
        auto owner = std::make_unique<run_handle>();
        int status = prepare(workers, count, edges, predecessors, successors, callback, context, *owner);
        if (status || !*owner) return status;
        *handle = owner.release();
        return 0;
    } catch (...) { return VYX_PARALLEL_RUNTIME_ERROR; }
}

int vyx_parallel_wait(void* handle) {
    return handle ? (*static_cast<run_handle*>(handle))->wait() : 0;
}

void vyx_parallel_on_finish(void* handle, vyx_parallel_notify notify, void* context) {
    if (handle) (*static_cast<run_handle*>(handle))->signal.subscribe(notify, context);
    else notify(context);
}

int32_t vyx_parallel_cancel(void* handle) {
    return handle && (*static_cast<run_handle*>(handle))->cancel();
}

int32_t vyx_parallel_is_cancelled() { return current_graph && current_graph->cancelled(); }

void vyx_parallel_release(void* handle) {
    std::unique_ptr<run_handle> owner(static_cast<run_handle*>(handle));
    if (owner) (*owner)->wait();
}

int vyx_parallel_run(int workers, int count, int edges,
                     const int* predecessors, const int* successors,
                     vyx_parallel_callback callback, void* context) {
    run_handle run;
    int status = prepare(workers, count, edges, predecessors, successors, callback, context, run);
    if (status || !run) return status;
    try { return run->wait(); }
    catch (...) { return VYX_PARALLEL_RUNTIME_ERROR; }
}

void vyx_parallel_detach(void* handle) { delete static_cast<run_handle*>(handle); }

uint64_t vyx_parallel_graph_id() {
    static std::atomic<uint64_t> next{0};
    auto id = next.load(std::memory_order_relaxed);
    do {
        if (id == std::numeric_limits<uint64_t>::max()) std::abort();
    } while (!next.compare_exchange_weak(id, id + 1, std::memory_order_relaxed));
    return id + 1;
}
