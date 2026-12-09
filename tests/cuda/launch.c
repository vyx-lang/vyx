#include "layout.h"
#include <stdio.h>
#include <string.h>

int main(void) {
    const size_t offsets[] = {0, 8, 12, 16, 32};
    const size_t sizes[] = {8, 1, 4, 16, 8};
    if (sample_kernel_count != 2 || sample_k0.count != 5 || strcmp(sample_k0.symbol, "store")) return 1;
    for (size_t i = 0; i < 5; ++i) {
        if (offsets[i] != sample_k0.params[i].offset || sizes[i] != sample_k0.params[i].size) return 2;
    }
    if (sample_k0.params[0].alignment != 8 || sample_k1.count != 0) return 3;
    vyx_cuda_module module;
    int status = sample_open(&module, 0);
    if (status == -1 || status == 100) return 77;
    if (status) { fprintf(stderr, "open: %d\n", status); return 4; }
    vyx_cuda_dim3 one = {1, 1, 1};
    uint64_t device = 0;
    const uint32_t aggregate[] = {0, 0, 9, 0};
    uint32_t result = 0;
    status = vyx_cuda_alloc(&module, &device, sizeof(result));
    if (!status) status = vyx_cuda_upload(&module, device, &result, sizeof(result));
    if (!status) status = sample_k0_launch(&module, one, one, 0, device, 12, 20, aggregate, 1.0);
    if (!status) status = sample_k1_launch(&module, one, one, 0);
    if (!status) status = vyx_cuda_synchronize(&module);
    if (!status) status = vyx_cuda_download(&module, &result, device, sizeof(result));
    if (device && vyx_cuda_free(&module, device)) return 5;
    if (vyx_cuda_close(&module)) return 6;
    if (status || result != 42) { fprintf(stderr, "launch: %d, result %u\n", status, result); return 7; }
    printf("CUDA kernel returned %u\n", result);
    return 0;
}
