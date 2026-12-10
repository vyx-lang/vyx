#include "parallel.h"

#include <oneapi/tbb/flow_graph.h>
#include <oneapi/tbb/task_arena.h>
#include <oneapi/tbb/task_group.h>

#include <algorithm>
#include <atomic>
#include <cstdlib>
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
    oneapi::tbb::task_group_context completion_context{oneapi::tbb::task_group_context::isolated};
    oneapi::tbb::task_group completion{completion_context};
    flow::graph graph;
    std::vector<std::unique_ptr<task_node>> nodes;
    std::atomic<int> status{0};
    bool joined = false;

    void fail(int result) {
        int success = 0;
        if (status.compare_exchange_strong(success, result)) graph.cancel();
    }

    void dispatch(const std::vector<int>& roots) {
        try {
            for (int root : roots) nodes[root]->try_put(flow::continue_msg{});
        } catch (...) {
            fail(VYX_PARALLEL_RUNTIME_ERROR);
        }
        try { graph.wait_for_all(); }
        catch (...) { fail(VYX_PARALLEL_RUNTIME_ERROR); }
    }

    void start(std::vector<int> roots) {
        // Enqueue a task with a wait handle. It can drive the entire graph
        // even when oneTBB's worker budget is limited to one CPU.
        arena.enqueue(completion.defer([this, roots = std::move(roots)] { dispatch(roots); }));
    }

    int wait() {
        if (!joined) {
            try { arena.execute([&] { completion.wait(); }); }
            catch (...) {
                // If joining the arena failed, still drain the enqueued work
                // before allowing its context and nodes to be destroyed.
                fail(VYX_PARALLEL_RUNTIME_ERROR);
                try { completion.wait(); } catch (...) {}
            }
            joined = true;
        }
        return status.load();
    }

    ~run_state() { wait(); }
};
}

int vyx_parallel_submit(int workers, int count, int edges,
                        const int* predecessors, const int* successors,
                        vyx_parallel_callback callback, void* context, void** handle) {
    if (!handle) return VYX_PARALLEL_INVALID_GRAPH;
    *handle = nullptr;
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

        oneapi::tbb::task_arena arena(std::min(workers, count), 0);
        std::unique_ptr<run_state> run;
        arena.execute([&] {
            run = std::make_unique<run_state>();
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
        run->start(std::move(roots));
        *handle = run.release();
        return 0;
    } catch (...) {
        return VYX_PARALLEL_RUNTIME_ERROR;
    }
}

int vyx_parallel_wait(void* handle) {
    return handle ? static_cast<run_state*>(handle)->wait() : 0;
}

void vyx_parallel_release(void* handle) {
    delete static_cast<run_state*>(handle);
}

int vyx_parallel_run(int workers, int count, int edges,
                     const int* predecessors, const int* successors,
                     vyx_parallel_callback callback, void* context) {
    void* handle = nullptr;
    int status = vyx_parallel_submit(workers, count, edges, predecessors, successors, callback, context, &handle);
    if (!status) status = vyx_parallel_wait(handle);
    vyx_parallel_release(handle);
    return status;
}

uint64_t vyx_parallel_graph_id() {
    static std::atomic<uint64_t> next{0};
    auto id = next.load(std::memory_order_relaxed);
    do {
        if (id == std::numeric_limits<uint64_t>::max()) std::abort();
    } while (!next.compare_exchange_weak(id, id + 1, std::memory_order_relaxed));
    return id + 1;
}
