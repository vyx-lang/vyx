#include "parallel.h"

#include <oneapi/tbb/flow_graph.h>
#include <oneapi/tbb/task_arena.h>

#include <algorithm>
#include <atomic>
#include <memory>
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
}

int vyx_parallel_run(int workers, int count, int edges,
                     const int* predecessors, const int* successors,
                     vyx_parallel_callback callback, void* context) {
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

        // A graph inherits the arena active at construction. Its descendants
        // and the caller therefore share this invocation's concurrency limit.
        oneapi::tbb::task_arena arena(std::min(workers, count));
        std::atomic<int> status{0};
        arena.execute([&] {
            flow::graph graph;
            std::vector<std::unique_ptr<task_node>> nodes;
            nodes.reserve(count);
            for (int i = 0; i < count; ++i) {
                nodes.push_back(std::make_unique<task_node>(graph, [&, i](flow::continue_msg) {
                    if (status.load() == 0) {
                        int result = callback(i, context);
                        if (result != 0) {
                            int expected = 0;
                            status.compare_exchange_strong(expected, result > 0 ? result : VYX_PARALLEL_RUNTIME_ERROR);
                            graph.cancel();
                        }
                    }
                    return flow::continue_msg{};
                }));
            }
            for (int i = 0; i < count; ++i)
                for (int next : outgoing[i]) flow::make_edge(*nodes[i], *nodes[next]);
            // A later root submission can fail while an earlier one is already
            // running. Drain outstanding tasks before destroying any nodes.
            try {
                for (int root : roots) nodes[root]->try_put(flow::continue_msg{});
            } catch (...) {
                graph.cancel();
                graph.wait_for_all();
                throw;
            }
            graph.wait_for_all();
        });
        return status.load();
    } catch (...) {
        return VYX_PARALLEL_RUNTIME_ERROR;
    }
}
