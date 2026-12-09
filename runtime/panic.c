/* The diagnostic sink borrows length-prefixed UTF-8 bytes for this call. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* The Vyx declaration returns usize, which follows the native size_t ABI. */
size_t rt_mem_size(int count, int words) {
    size_t unit = words ? sizeof(void *) : sizeof(int32_t);
    if (count < 0 || (size_t)count > SIZE_MAX / unit) {
        fputs("bootstrap allocation size overflow\n", stderr);
        exit(1);
    }
    return (size_t)count * unit;
}

int rt_panic(const void *view) {
    uint32_t length;
    memcpy(&length, view, sizeof length);
    fwrite((const unsigned char *)view + sizeof length, 1, length, stderr);
    fputc('\n', stderr);
    exit(1);
}

// Each environment starts with the native destructor generated for its layout.
void *__vyx_env_alloc(size_t bytes) {
    void *env = malloc(bytes);
    if (!env) { fputs("closure allocation failed\n", stderr); exit(1); }
    return env;
}
void __vyx_env_release(void *env) {
    if (env) {
        void (*destroy)(void *);
        memcpy(&destroy, env, sizeof destroy);
        destroy(env);
        free(env);
    }
}
