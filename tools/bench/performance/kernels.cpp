#include <cstdint>
#include <cstdio>
#include <cstdlib>

using std::uint32_t;

static uint32_t scalar(uint32_t seed) {
    uint32_t state = seed;
    for (int i = 0; i < 48000000; ++i) {
        state = state * 1664525u + 1013904223u + state / 65536u;
    }
    return state;
}

static uint32_t memory(uint32_t seed) {
    constexpr uint32_t count = 262144;
    auto links = static_cast<uint32_t*>(std::malloc(count * sizeof(uint32_t)));
    if (!links) { return 0; }
    const uint32_t increment = 1013904223u + seed * 2u;
    for (uint32_t i = 0; i < count; ++i) {
        links[i] = (i * 1664525u + increment) % count;
    }
    uint32_t index = seed % count;
    for (int step = 0; step < 20000000; ++step) {
        index = links[index];
    }
    std::free(links);
    return index;
}

int main() {
    const int workload = std::getchar();
    const int seed = std::getchar();
    if (seed < 0) { return 1; }
    uint32_t value;
    if (workload == 65) { value = scalar(seed); }
    else if (workload == 66) { value = memory(seed); }
    else { return 1; }
    for (uint32_t divisor = 268435456; divisor > 0; divisor /= 16) {
        const int digit = (value / divisor) % 16;
        std::putchar(digit < 10 ? 48 + digit : 55 + digit);
    }
    std::putchar(10);
    return 0;
}
