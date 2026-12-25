# `std:gpu` — NVPTX 设备端

`std.gpu` 是 GPU Kernel 的设备侧坐标库，与宿主的 [`std:cuda`](../cuda/README.md) 分离。它仅在 `nvptx64-nvidia-cuda` 等 CUDA ABI 下提供源码。内建线程索引、内存、同步、Warp 与 Tensor Core 指令由 Vyx 编译器直接降低为 NVVM/LLVM/PTX，不需要 C 设备胶水。

```toml
[dependencies]
gpu_device = "std:gpu"
[targets.gpu]
kind = "nvptx"
sources = ["kernel.vyx"]
deps = ["gpu_device"]
kernels = ["add"]
```

```vyx
module gpu_ops;
use std.gpu;

export "C" {
    fn add(out: *f32, a: *f32, b: *f32, n: usize) -> void {
        let i = linear_index();
        if (i < n) { out[i] = a[i] + b[i]; }
    }
}
```

`thread_index()`、`block_index()`、`block_dimensions()`、`grid_dimensions()` 返回 `Dim3`；`global_index()` 返回 `Index3`（分轴 `usize`）；`linear_index()`、`local_linear_index()`、`block_linear_index()` 以 x 轴为最快变化轴，将 3D 启动展平。另有 `threads_per_block()`、`lane_id()`、`warp_size()`。

同步、Warp 和共享内存直接使用语言内建函数，而不是隐藏在普通函数封装后面。静态共享内存的分配身份属于调用点；收敛指令要求同一个参与集合。参见 [GPU 后端指南](../../docs/gpu.md) 的完整内建列表、Tensor Core 精度及启动契约和 [设备端测试](../../tests/gpu_foundation.vyx)。
