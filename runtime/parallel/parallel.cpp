#include "parallel.h"
#include "completion.h"

#include <oneapi/tbb/flow_graph.h>
#include <oneapi/tbb/task_arena.h>

#include <algorithm>
#include <atomic>
#include <cstdlib>
#include <future>
#include <limits>
#include <memory>
#include <utility>
#include <vector>

namespace {
namespace flow = oneapi::tbb::flow;
using task_node = flow::continue_node<flow::continue_msg>;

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

// Constructed inside the selected arena so the graph retains that arena
// after submit returns. Nodes must stay alive through the last callback.
struct run_state {
    oneapi::tbb::task_arena arena{oneapi::tbb::attach{}};
    flow::graph graph;
    std::vector<int> roots;
    std::vector<std::unique_ptr<task_node>> nodes;
    std::atomic<int> status{0};
    std::atomic<bool> started{false};
    std::promise<int> completion;
    completion_signal signal;
    std::shared_future<int> result{completion.get_future()};

    void fail(int result) {
        int success = 0;
        if (status.compare_exchange_strong(success, result)) graph.cancel();
    }

    int dispatch() {
        try {
            for (int root : roots) nodes[root]->try_put(flow::continue_msg{});
        } catch (...) {
            fail(VYX_PARALLEL_RUNTIME_ERROR);
        }
        try { graph.wait_for_all(); }
        catch (...) { fail(VYX_PARALLEL_RUNTIME_ERROR); }
        return status.load();
    }

    void drive() {
        if (started.exchange(true)) return;
        dispatch();
        signal.finish([&] { completion.set_value(status.load()); });
    }

    int wait() {
        // An enqueued task is only eligible for execution at the outermost
        // dispatch level. Joiners can drive the graph, or wait outside the
        // arena if the background task has already started it.
        if (!started.load()) {
            try { arena.execute([this] { drive(); }); }
            catch (...) { fail(VYX_PARALLEL_RUNTIME_ERROR); }
        }
        return result.get();
    }
};

using run_handle = std::shared_ptr<run_state>;

int prepare(int workers, int count, int edges, const int* predecessors, const int* successors,
            vyx_parallel_callback callback, void* context, bool background, run_handle& run) {
    if (workers < 1 || count < 0 || edges < 0 || (count && !callback) ||
        (edges && (!predecessors || !successors))) return VYX_PARALLEL_INVALID_GRAPH;

    try {
        std::vector<std::vector<int>> outgoing(count);
        std::vector<int> incoming(count);
        for (int i = 0; i < edges; ++i) {
            int from = predecessors[i], to = successors[i];
            if (from < 0 || from >= count || to < 0 || to >= count)
                return VYX_PARALLEL_INVALID_GRAPH;
            outgoing[from].push_back(to);
            ++incoming[to];
        }
        std::vector<int> roots;
        if (!validate(outgoing, incoming, roots)) return VYX_PARALLEL_INVALID_GRAPH;
        if (!count) return 0;

        oneapi::tbb::task_arena arena(std::min(workers, count), background ? 0 : 1);
        arena.execute([&] {
            run = std::make_shared<run_state>();
            run->roots = std::move(roots);
            run->nodes.reserve(count);
            for (int i = 0; i < count; ++i) {
                run->nodes.push_back(std::make_unique<task_node>(run->graph,
                    [state = run.get(), callback, context, i](flow::continue_msg) {
                        if (state->status.load() == 0) {
                            try {
                                int result = callback(i, context);
                                if (result) state->fail(result > 0 ? result : VYX_PARALLEL_RUNTIME_ERROR);
                            } catch (...) { state->fail(VYX_PARALLEL_RUNTIME_ERROR); }
                        }
                        return flow::continue_msg{};
                    }));
            }
            for (int i = 0; i < count; ++i)
                for (int next : outgoing[i]) flow::make_edge(*run->nodes[i], *run->nodes[next]);
        });
        return 0;
    } catch (...) {
        return VYX_PARALLEL_RUNTIME_ERROR;
    }
}
}

int vyx_parallel_submit(int workers, int count, int edges,
                        const int* predecessors, const int* successors,
                        vyx_parallel_callback callback, void* context, void** handle) {
    if (!handle) return VYX_PARALLEL_INVALID_GRAPH;
    *handle = nullptr;
    run_handle run;
    int status = prepare(workers, count, edges, predecessors, successors, callback, context, true, run);
    if (status || !run) return status;
    try {
        auto owner = std::make_unique<run_handle>(run);
        run->arena.enqueue([weak = std::weak_ptr<run_state>(run)] {
            if (auto queued = weak.lock()) queued->drive();
        });
        *handle = owner.release();
        return 0;
    } catch (...) {
        // Prevent the queued task from starting after a failed submission.
        if (run->started.exchange(true)) run->result.wait();
        return VYX_PARALLEL_RUNTIME_ERROR;
    }
}

int vyx_parallel_wait(void* handle) {
    return handle ? (*static_cast<run_handle*>(handle))->wait() : 0;
}

void vyx_parallel_on_finish(void* handle, vyx_parallel_notify notify, void* context) {
    if (handle) (*static_cast<run_handle*>(handle))->signal.subscribe(notify, context);
    else notify(context);
}

int32_t vyx_parallel_cancel(void* handle) {
    if (!handle) return 0;
    auto& run = *static_cast<run_handle*>(handle);
    return run->signal.cancel([&] {
        // Each node checks status before entering user code. Let already
        // running callbacks unwind normally and drain the remaining edges.
        int success = 0;
        return run->status.compare_exchange_strong(success, VYX_PARALLEL_CANCELLED);
    });
}

void vyx_parallel_release(void* handle) {
    std::unique_ptr<run_handle> owner(static_cast<run_handle*>(handle));
    if (owner) (*owner)->wait();
}

int vyx_parallel_run(int workers, int count, int edges,
                     const int* predecessors, const int* successors,
                     vyx_parallel_callback callback, void* context) {
    run_handle run;
    int status = prepare(workers, count, edges, predecessors, successors, callback, context, false, run);
    if (status || !run) return status;
    try { return run->arena.execute([&] { return run->dispatch(); }); }
    catch (...) { return VYX_PARALLEL_RUNTIME_ERROR; }
}

uint64_t vyx_parallel_graph_id() {
    static std::atomic<uint64_t> next{0};
    auto id = next.load(std::memory_order_relaxed);
    do {
        if (id == std::numeric_limits<uint64_t>::max()) std::abort();
    } while (!next.compare_exchange_weak(id, id + 1, std::memory_order_relaxed));
    return id + 1;
}
