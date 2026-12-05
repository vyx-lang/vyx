#include <stdint.h>
#include <string.h>

void *vyx_pointer_region_create(void *, int64_t, int32_t, int32_t);
void *vyx_pointer_region_delete(void *);
void vyx_pointer_region_set_dimension(void *, int32_t, int32_t, int64_t, int64_t);
int32_t vyx_pointer_region_rank(void *);
int32_t vyx_pointer_handle_alive(void *, void *);
void *vyx_pointer_allocation_register(void *, int64_t);
void vyx_pointer_allocation_unregister(void *);
int32_t vxc_test_memory_begin(void);
int64_t vxc_test_memory_end(void);

enum { CELLS = 4096, ROUNDS = 64 };
static int64_t cells[CELLS], unrelated[2], owned[2];
static void *shared[CELLS], *exclusive[CELLS];

static int check_deleted_keys(void) {
    enum { KEYS = 32768 };
    static uint64_t values[KEYS];

    if (vxc_test_memory_begin()) return 1;
    for (int i = 0; i < KEYS; ++i) {
        void *handle = vyx_pointer_region_create(&values[i], sizeof values[i], 0, 0);
        if (!handle || !vyx_pointer_handle_alive(&values[i], handle)) return 2;
        if (vyx_pointer_region_delete(handle) ||
            vyx_pointer_handle_alive(&values[i], handle)) return 3;
    }
    int64_t growth = vxc_test_memory_end();
    return growth >= 0 && growth <= 4 * 1024 * 1024 ? 0 : 4;
}

static int check_dense_keys(void) {
    enum { KEYS = 131072 };
    static uint8_t values[KEYS];
    static void *handles[KEYS];

    vyx_pointer_allocation_register(values, sizeof values);
    for (int i = 0; i < KEYS; ++i) {
        handles[i] = vyx_pointer_region_create(&values[i], 1, 0, 1);
        if (!handles[i] || !vyx_pointer_handle_alive(&values[i], handles[i])) return 1;
    }
    // Revisit all keys after table growth, including byte offsets that share
    // the same aligned word. Their descriptor identities must stay distinct.
    for (int i = KEYS - 1; i >= 0; --i) {
        if (handles[i] != vyx_pointer_region_create(&values[i], 1, 0, 1)) return 2;
        if (i && handles[i] == handles[i - 1]) return 3;
    }
    vyx_pointer_allocation_unregister(values);
    vyx_pointer_allocation_register(values, sizeof values);
    for (int i = 0; i < KEYS; i += 257) {
        if (vyx_pointer_handle_alive(&values[i], handles[i])) return 4;
        void *fresh = vyx_pointer_region_create(&values[i], 1, 0, 1);
        if (!fresh || fresh == handles[i] || !vyx_pointer_handle_alive(&values[i], fresh)) return 5;
    }
    vyx_pointer_allocation_unregister(values);
    return 0;
}

int main(int argc, char **argv) {
    if (argc > 1 && strcmp(argv[1], "dense") == 0) return check_dense_keys();
    if (argc > 1) return check_deleted_keys();
    if (vxc_test_memory_begin()) return 1;
    for (int i = 0; i < CELLS; ++i) {
        shared[i] = vyx_pointer_region_create(&cells[i], sizeof cells[i], 0, 1);
        exclusive[i] = vyx_pointer_region_create(&cells[i], sizeof cells[i], 0, 2);
        if (!shared[i] || !exclusive[i] || shared[i] == exclusive[i]) return 2;
    }
    for (int round = 0; round < ROUNDS; ++round) {
        vyx_pointer_allocation_register(unrelated, sizeof unrelated);
        for (int i = 0; i < CELLS; ++i) {
            if (shared[i] != vyx_pointer_region_create(&cells[i], sizeof cells[i], 0, 1)) return 3;
            if (exclusive[i] != vyx_pointer_region_create(&cells[i], sizeof cells[i], 0, 2)) return 4;
        }
        vyx_pointer_allocation_unregister(unrelated);
    }
    int64_t growth = vxc_test_memory_end();
    if (growth < 0 || growth > 4 * 1024 * 1024) return 5;
    void *shaped = vyx_pointer_region_create(cells, sizeof cells[0], 2, 1);
    if (!shaped || shaped == shared[0]) return 6;
    vyx_pointer_region_set_dimension(shaped, 1, 0, 1, sizeof cells[0]);
    if (vyx_pointer_region_rank(shaped) != 1 || vyx_pointer_region_rank(shared[0]) != 0) return 7;
    vyx_pointer_allocation_register(cells, sizeof cells);
    vyx_pointer_allocation_unregister(cells);
    if (vyx_pointer_handle_alive(cells, shared[0]) || vyx_pointer_handle_alive(cells, shaped)) return 8;
    vyx_pointer_allocation_register(cells, sizeof cells);
    void *fresh = vyx_pointer_region_create(cells, sizeof cells[0], 0, 1);
    if (!fresh || fresh == shared[0] || !vyx_pointer_handle_alive(cells, fresh)) return 9;
    void *owner = vyx_pointer_region_create(owned, sizeof owned, 1, 0);
    if (!owner || vyx_pointer_region_create(owned, sizeof owned, 1, 0) != owner) return 10;
    if (vyx_pointer_region_delete(owner) != 0 || !vyx_pointer_handle_alive(owned, owner)) return 11;
    if (vyx_pointer_region_delete(owner) != owned || vyx_pointer_handle_alive(owned, owner)) return 12;
    if (vyx_pointer_region_delete(owner) != 0) return 13;
    return 0;
}
