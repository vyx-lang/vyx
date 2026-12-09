// Preserve the C entry points used by previously compiled Vyx objects.
#include <stddef.h>
#include <stdio.h>
#include <string.h>

extern size_t _ZN3vyx7runtime5panic13checked_bytesEii(int, int);
extern int _ZN3vyx7runtime5panic13panic_messageERKu7vyx_str(const void *);
extern void *_ZN3vyx7runtime5panic12allocate_envEu9vyx_usize(size_t);
extern void _ZN3vyx7runtime5panic11release_envEPv(void *);

size_t rt_mem_size(int count, int words) {
    return _ZN3vyx7runtime5panic13checked_bytesEii(count, words);
}

int rt_panic(const void *view) {
    return _ZN3vyx7runtime5panic13panic_messageERKu7vyx_str(view);
}

void *__vyx_env_alloc(size_t bytes) {
    return _ZN3vyx7runtime5panic12allocate_envEu9vyx_usize(bytes);
}

void __vyx_env_release(void *env) {
    _ZN3vyx7runtime5panic11release_envEPv(env);
}

// The pinned bootstrap compiler predates the Vyx cfn type.
void rt_call_env_destructor(void *env) {
    void (*destroy)(void *);
    memcpy(&destroy, env, sizeof destroy);
    destroy(env);
}

FILE *rt_stdout_stream(void) { return stdout; }
FILE *rt_stderr_stream(void) { return stderr; }
