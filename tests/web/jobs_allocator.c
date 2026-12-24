#include <stddef.h>
#include <stdint.h>
extern void *malloc(size_t);
extern void *realloc(void *, size_t);
extern void free(void *);
extern int posix_memalign(void **, size_t, size_t);

int32_t allocator_probe(void) {
    const size_t n = 256 * 1024;
    unsigned char *small = malloc(n);
    if (!small) return 1;
    small[0] = 0x31; small[n - 1] = 0x42;
    unsigned char *grown = realloc(small, n * 2);
    if (!grown || grown[0] != 0x31 || grown[n - 1] != 0x42) return 2;
    void *wide = NULL;
    if (posix_memalign(&wide, 4096, n) || ((uintptr_t)wide & 4095)) return 3;
    free(wide); free(grown);
    return 42;
}
