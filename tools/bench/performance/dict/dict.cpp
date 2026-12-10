#include <cstdint>
#include <unordered_map>

extern "C" {
    uint32_t bench_init();
    const uint32_t *bench_keys(), *bench_hits(), *bench_misses();
    void bench_stamp();
    int bench_finish(uint64_t, uint32_t, uint64_t, uint32_t, uint32_t, uint32_t);
}

int main() {
    const auto n = bench_init();
    const auto keys = bench_keys(), hits = bench_hits(), misses = bench_misses();
    std::unordered_map<uint32_t, uint32_t> map;
    uint64_t sum = 0, updated = 0;
    uint32_t false_hits = 0, removed = 0;

    bench_stamp();
    for (uint32_t i = 0; i < n; ++i) map.emplace(keys[i], i + 1);
    const auto initial = map.size();
    bench_stamp();
    for (uint32_t i = 0; i < n; ++i) {
        auto pos = map.find(hits[i]);
        if (pos != map.end()) sum += pos->second;
    }
    bench_stamp();
    for (uint32_t i = 0; i < n; ++i) false_hits += map.contains(misses[i]);
    bench_stamp();
    for (uint32_t i = 0; i < n; ++i) {
        auto pos = map.find(hits[i]);
        if (pos != map.end()) updated += ++pos->second;
    }
    bench_stamp();
    for (uint32_t i = n; i != 0; --i) {
        removed += static_cast<uint32_t>(map.erase(hits[i-1]));
    }
    bench_stamp();
    return bench_finish(sum, false_hits, updated, removed, initial, map.size());
}
