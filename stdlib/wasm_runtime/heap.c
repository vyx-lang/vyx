/* Freestanding allocator and closure runtime for the explicitly
   single-threaded wasm32-unknown-unknown SDK profiles. */
#include <stddef.h>
#include <stdint.h>
#if !defined(__wasm32__) || defined(__wasm_atomics__)
#error "This allocator is for single-threaded bare wasm32 only"
#endif

extern unsigned char __heap_base;
typedef struct span {
    size_t size;
    struct span *next;
} span;
typedef struct allocation {
    uintptr_t start;
    size_t span_size, size;
} allocation;
static span *free_spans;
static uintptr_t top;

static uintptr_t aligned(uintptr_t value, size_t alignment) {
    const uintptr_t mask = alignment - 1;
    if (value > UINTPTR_MAX - mask) return 0;
    return (value + mask) & ~mask;
}
static int fit(uintptr_t start, size_t bytes, size_t align, uintptr_t *payload, uintptr_t *past) {
    if (start > UINTPTR_MAX - sizeof(allocation)) return 0;
    *payload = aligned(start + sizeof(allocation), align);
    if (!*payload || bytes > UINTPTR_MAX - *payload) return 0;
    *past = aligned(*payload + bytes, _Alignof(span));
    return *past && *past >= *payload;
}
static void insert_span(uintptr_t start, size_t size) {
    span *block = (span *)start;
    block->size = size;
    span **link = &free_spans;
    span *prior = NULL;
    while (*link && (uintptr_t)*link < start) {
        prior = *link;
        link = &prior->next;
    }
    block->next = *link;
    *link = block;
    if (block->next && start + size == (uintptr_t)block->next) {
        block->size += block->next->size;
        block->next = block->next->next;
    }
    if (prior && (uintptr_t)prior + prior->size == start) {
        prior->size += block->size;
        prior->next = block->next;
    }
}
static void *allocate(size_t bytes, size_t align) {
    if (!bytes) bytes = 1;
    if (align < 16) align = 16;
    if ((align & (align - 1))) return NULL;
    uintptr_t start, payload, past;
    span **link = &free_spans;
    while (*link) {
        span *block = *link;
        start = (uintptr_t)block;
        if (fit(start, bytes, align, &payload, &past) && past - start <= block->size) {
            size_t total = block->size;
            size_t used = past - start;
            *link = block->next;
            if (total - used >= sizeof(span)) insert_span(past, total - used);
            else used = total;
            allocation *info = (allocation *)payload - 1;
            *info = (allocation){start, used, bytes};
            return (void *)payload;
        }
        link = &block->next;
    }
    if (!top) top = aligned((uintptr_t)&__heap_base, _Alignof(span));
    start = top;
    if (!fit(start, bytes, align, &payload, &past)) return NULL;
    const uint64_t current = (uint64_t)__builtin_wasm_memory_size(0) * 65536u;
    if (past > current) {
        const size_t pages = (size_t)(((uint64_t)past - current + 65535u) / 65536u);
        if (__builtin_wasm_memory_grow(0, pages) == (size_t)-1) return NULL;
    }
    top = past;
    allocation *info = (allocation *)payload - 1;
    *info = (allocation){start, past - start, bytes};
    return (void *)payload;
}

void *malloc(size_t bytes) { return allocate(bytes, 16); }
void free(void *ptr) {
    if (!ptr) return;
    allocation info = *((allocation *)ptr - 1);
    insert_span(info.start, info.span_size);
}

// Volatile byte accesses prevent optimizers recognizing and recursively
// replacing these freestanding implementations with libc calls.
void *memcpy(void *dst, const void *src, size_t count) {
    volatile unsigned char *d = dst;
    const volatile unsigned char *s = src;
    for (size_t i = 0; i < count; ++i) d[i] = s[i];
    return dst;
}
void *memmove(void *dst, const void *src, size_t count) {
    volatile unsigned char *d = dst;
    const volatile unsigned char *s = src;
    if ((uintptr_t)d <= (uintptr_t)s) for (size_t i = 0; i < count; ++i) d[i] = s[i];
    else while (count) { --count; d[count] = s[count]; }
    return dst;
}
void *memset(void *dst, int value, size_t count) {
    volatile unsigned char *d = dst;
    for (size_t i = 0; i < count; ++i) d[i] = (unsigned char)value;
    return dst;
}
int memcmp(const void *a, const void *b, size_t count) {
    const volatile unsigned char *x = a, *y = b;
    for (size_t i = 0; i < count; ++i) if (x[i] != y[i]) return (int)x[i] - (int)y[i];
    return 0;
}
void *realloc(void *ptr, size_t bytes) {
    if (!ptr) return malloc(bytes);
    if (!bytes) { free(ptr); return NULL; }
    size_t old = ((allocation *)ptr - 1)->size;
    void *result = malloc(bytes);
    if (!result) return NULL;
    memcpy(result, ptr, old < bytes ? old : bytes);
    free(ptr);
    return result;
}
int posix_memalign(void **out, size_t alignment, size_t size) {
    if (alignment < sizeof(void *) || (alignment & (alignment - 1))) return 22;
    void *result = allocate(size, alignment);
    if (!result) return 12;
    *out = result;
    return 0;
}

__attribute__((noreturn)) void abort(void) { __builtin_trap(); }
int32_t rt_panic(const void *message, size_t size) { (void)message; (void)size; abort(); }
void *__vyx_env_alloc(size_t bytes) {
    void *result = malloc(bytes);
    if (!result) abort();
    return result;
}
void __vyx_env_release(void *env) {
    if (!env) return;
    void (*destroy)(void *) = *(void (**)(void *))env;
    destroy(env);
    free(env);
}

// These two default callbacks use the Vyx Itanium ABI with its distinct
// native-sized integer encoding. They are not user-facing C symbols.
void *vyx_heap_default_allocate(void *, size_t, size_t)
    __asm__("_Z24rt_heap_default_allocatePvu9vyx_usizeS0_");
void *vyx_heap_default_allocate(void *env, size_t bytes, size_t alignment) {
    (void)env;
    if (!alignment || (alignment & (alignment - 1))) return NULL;
    return allocate(bytes, alignment);
}
void vyx_heap_default_release(void *, void *, size_t, size_t)
    __asm__("_Z23rt_heap_default_releasePvS_u9vyx_usizeS0_");
void vyx_heap_default_release(void *env, void *ptr, size_t bytes, size_t alignment) {
    (void)env; (void)bytes; (void)alignment;
    free(ptr);
}

// The counted heap ABI keeps the allocator's original payload address and
// stores the release closure after the contiguous elements. Bare Wasm is
// explicitly single-threaded, so the native registry's locks are unnecessary;
// nevertheless each live counted allocation must have independently tracked
// metadata, including allocations from user-provided callbacks.
typedef struct heap_count_node {
    void *payload;
    size_t count;
    struct heap_count_node *next;
} heap_count_node;
static heap_count_node *heap_count_registry[64];
static size_t heap_count_bucket(const void *address) {
    const uintptr_t bits = (uintptr_t)address;
    return ((bits >> 4) ^ (bits >> 12)) & 63u;
}
void vyx_heap_count_record(void *, size_t)
    __asm__("_Z20rt_heap_count_recordPvu9vyx_usize");
void vyx_heap_count_record(void *address, size_t count) {
    if (count <= 1) return;
    heap_count_node *node = malloc(sizeof(*node));
    if (!node) abort();
    const size_t bucket = heap_count_bucket(address);
    *node = (heap_count_node){address, count, heap_count_registry[bucket]};
    heap_count_registry[bucket] = node;
}
size_t vyx_heap_count_take(void *) __asm__("_Z18rt_heap_count_takePv");
size_t vyx_heap_count_take(void *address) {
    heap_count_node **link = &heap_count_registry[heap_count_bucket(address)];
    while (*link) {
        heap_count_node *node = *link;
        if (node->payload == address) {
            *link = node->next;
            const size_t count = node->count;
            // Remove metadata before the compiler invokes user drop/release.
            free(node);
            return count;
        }
        link = &node->next;
    }
    // Allocations without a count entry retain the scalar ABI.
    return 1;
}
size_t vyx_heap_count_bytes(size_t, size_t, size_t, size_t, size_t)
    __asm__("_Z19rt_heap_count_bytesu9vyx_usizeS_S_S_S_");
size_t vyx_heap_count_bytes(size_t count, size_t stride, size_t tail,
                            size_t tail_align, size_t alignment) {
    if (!tail_align || !alignment || (stride && count > SIZE_MAX / stride)) return 0;
    const size_t payload = count * stride;
    const size_t tail_rem = payload % tail_align;
    const size_t tail_pad = tail_rem ? tail_align - tail_rem : 0;
    if (payload > SIZE_MAX - tail_pad) return 0;
    const size_t offset = payload + tail_pad;
    if (offset > SIZE_MAX - tail) return 0;
    const size_t end = offset + tail;
    const size_t end_rem = end % alignment;
    const size_t end_pad = end_rem ? alignment - end_rem : 0;
    if (end > SIZE_MAX - end_pad) return 0;
    return end + end_pad;
}

// Vyx passes a str view as its data pointer and native-sized byte length.
// The wasm backend lowers these aggregate views to scalar table arguments.
int32_t vyx_wasm_derive_cmp(const unsigned char *, size_t, const unsigned char *, size_t)
    __asm__("_Z13rt_derive_cmpRKu7vyx_strS1_");
int32_t vyx_wasm_derive_cmp(const unsigned char *a, size_t n, const unsigned char *b, size_t m) {
    size_t i = 0;
    for (; i < n && i < m; ++i) {
        if (a[i] < b[i]) return -1;
        if (a[i] > b[i]) return 1;
    }
    return n < m ? -1 : n > m ? 1 : 0;
}
uint64_t vyx_wasm_derive_hash(const unsigned char *, size_t)
    __asm__("_Z14rt_derive_hashRKu7vyx_str");
uint64_t vyx_wasm_derive_hash(const unsigned char *s, size_t n) {
    uint64_t value = 0;
    for (size_t i = 0; i < n; ++i) value = value * UINT64_C(16777619) + s[i];
    return value;
}
