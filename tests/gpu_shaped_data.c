#include "gpu.ptx.h"

#include <math.h>
#include <stdio.h>

enum { Rows = 17, Inner = 9, Columns = 19, Count = Rows * Columns, Padding = 2 };

static int exercise(vyx_cuda_module *device) {
    float a[Rows * Inner], b[Inner * Columns];
    float product[Count], relu[Count], normal[Count], actual[Count + Padding];
    double input[] = {-800, -745, -700, -30, -1, 0, 1}, probabilities[7];
    uint64_t memory[7] = {0};
    const size_t sizes[] = {sizeof(a), sizeof(b), sizeof(actual), sizeof(actual), sizeof(actual),
                            sizeof(input), sizeof(probabilities)};
    const vyx_cuda_dim3 block = {64, 1, 1}, cells = {(Count + 63) / 64, 1, 1}, one = {1, 1, 1};
    int status = 0;

    for (int i = 0; i < Rows * Inner; ++i) a[i] = ((i * 5) % 19 - 9) * 0.125f;
    for (int i = 0; i < Inner * Columns; ++i) b[i] = ((i * 11) % 23 - 11) * 0.125f;
    for (int row = 0; row < Rows; ++row) {
        float max = 0, sum = 0;
        for (int col = 0; col < Columns; ++col) {
            const int i = row * Columns + col;
            float value = 0;
            for (int k = 0; k < Inner; ++k) value += a[row * Inner + k] * b[k * Columns + col];
            product[i] = value;
            relu[i] = fmaxf(0, value);
            max = fmaxf(max, relu[i]);
        }
        for (int col = 0; col < Columns; ++col) {
            const int i = row * Columns + col;
            normal[i] = expf(relu[i] - max);
            sum += normal[i];
        }
        for (int col = 0; col < Columns; ++col) normal[row * Columns + col] /= sum;
    }

    for (unsigned i = 0; i < sizeof(memory) / sizeof(memory[0]) && !status; ++i)
        status = vyx_cuda_alloc(device, &memory[i], sizes[i]);
    if (!status) status = vyx_cuda_upload(device, memory[0], a, sizeof(a));
    if (!status) status = vyx_cuda_upload(device, memory[1], b, sizeof(b));
    if (!status) status = vyx_cuda_upload(device, memory[5], input, sizeof(input));
    for (int i = 0; i < Count + Padding; ++i) actual[i] = -123;
    for (int i = 2; i <= 4 && !status; ++i) status = vyx_cuda_upload(device, memory[i], actual, sizeof(actual));
    if (!status) status = vyx_gpu_launch_multiply(device, cells, block, 0, memory[2], memory[0], memory[1]);
    if (!status) status = vyx_gpu_launch_activate(device, cells, block, 0, memory[3], memory[2]);
    if (!status) status = vyx_gpu_launch_normalize(device, one, block, 0, memory[4], memory[3]);
    if (!status) status = vyx_cuda_download(device, actual, memory[4], sizeof(actual));
    for (int i = 0; i < Count && !status; ++i) {
        if (!(fabsf(actual[i] - normal[i]) < 2e-6f)) status = -10;
    }
    if (!status && (actual[Count] != -123 || actual[Count + 1] != -123)) status = -11;
    if (!status) status = vyx_gpu_launch_fused(device, cells, block, 0, memory[4], memory[2], memory[3], memory[2]);
    if (!status) status = vyx_cuda_download(device, actual, memory[4], sizeof(actual));
    for (int i = 0; i < Count && !status; ++i) {
        if (actual[i] != fmaf(product[i], relu[i], product[i])) status = -12;
    }
    if (!status) status = vyx_gpu_launch_normalize_double(device, one, block, 0, memory[6], memory[5]);
    if (!status) status = vyx_cuda_download(device, probabilities, memory[6], sizeof(probabilities));
    double sum = 0;
    for (int i = 0; i < 7; ++i) sum += exp(input[i] - 1);
    for (int i = 0; i < 7 && !status; ++i) {
        const double expected = exp(input[i] - 1) / sum;
        if (!(fabs(probabilities[i] - expected) <= fmax(expected * 1e-13, 5e-324))) status = -13;
    }
    for (unsigned i = 0; i < sizeof(memory) / sizeof(memory[0]); ++i) {
        if (!memory[i]) continue;
        const int freed = vyx_cuda_free(device, memory[i]);
        if (!status) status = freed;
    }
    return status;
}

int main(void) {
    vyx_cuda_module device;
    int status = vyx_gpu_open(&device, 0);
    if (status == -1 || status == 100) return 77;
    if (!status) {
        status = exercise(&device);
        const int closed = vyx_cuda_close(&device);
        if (!status) status = closed;
    }
    if (status) fprintf(stderr, "GPU data test returned %d\n", status);
    return status != 0;
}
