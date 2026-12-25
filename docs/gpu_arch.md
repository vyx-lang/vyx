# 架构专属 GPU 原语（Hopper WGMMA / TMA / Blackwell tcgen05）

这些是 Vyx 编译器的设备端内建操作，直接发射原生 PTX，无软件回退。它们是显式低层 CUDA 原语，需要调用者提供相应的共享内存布局、统一参与规则、正确的 launch geometry 与异步生命周期。它们与普通 `matmul_*_into` 的边界检查和数据布局不同，不要将原始描述符混用。

| 特性 | 目标 | 低层操作 |
| --- | --- | --- |
| WGMMA | `sm_90a`，PTX 8.0+ | `gpu_wgmma_f16_m64n8k16`、`gpu_wgmma_bf16_m64n8k16` |
| TMA | SM90+，PTX 8.0+ | 1–5D bulk load/store、mbarrier、proxy fence、bulk group |
| Blackwell tcgen05 | SM100a/101a/103a 架构专属，PTX 8.6+（各目标最低 ISA 由工具链决定） | tensor memory allocate/free、FP16/TF32 MMA、commit、tensor-memory ld/st、同步 fence |

目标架构能力不是简单的 SM 数字大小排序。RTX 5080 的 SM120 支持 TMA，但不提供 Hopper 的 WGMMA 或数据中心 Blackwell 的 tcgen05 Tensor Memory 指令；SM90a、SM100a 的 CUBIN 只能在匹配的设备上运行。

## WGMMA

`gpu_wgmma_f16_m64n8k16(out:*f32, a_desc:u64, b_desc:u64)` 与 BF16 版本计算 D=A*B，M=64,N=8,K=16。每个 Warpgroup 的 128 个线程均必须执行该调用，不能分歧。输出指针指向当前线程独占的四个 f32 累加器槽，顺序为 PTX ISA 的输出寄存器碎片顺序。该操作在同一段不可拆分的内联 PTX 中发射 fence、WGMMA、commit 和 wait，返回时累加器已完成，不能把它当成跨调用的流水线调度原语。描述符必须在每个 warpgroup 内一致。

通过 `gpu_smem_address(ptr)` 将真正的共享内存指针转换为 32 位共享地址。普通全局/局部指针不合法。无 swizzle 的原始描述符格式：

```vyx
fn no_swizzle_descriptor(base:u32, leading:u32, stride:u32)->u64 {
    return ((base as u64) >> 4) | (((leading as u64) >> 4) << 16)
        | (((stride as u64) >> 4) << 32);
}
```

三个地址/字节偏移都必须在 0..0x3ffff 且 16 字节对齐，leading / stride 是 ISA 定义的 canonical shared layout 偏移，不是任意普通矩阵行宽。调用前确保共享数据已写入且可见于 async proxy。具体输入布局与寄存器碎片参考 [NVIDIA PTX ISA — asynchronous warpgroup MMA](https://docs.nvidia.com/cuda/archive/12.8.0/parallel-thread-execution/index.html#asynchronous-warpgroup-level-matrix-instructions)。[编译示例](../tests/cuda/arch_wgmma.vyx) 验证 FP16/BF16 的真实 PTX、SM90a CUBIN 及 HGMMA 机器指令，不声称已在 Hopper 真机运行。

## TMA（Tensor Memory Accelerator）

显式 API：

- `gpu_smem_address(ptr)->u32`：共享内存地址；只能给真正的 shared 内存。
- `gpu_mbarrier_init(bar:u32, arrivals:u32)` / `gpu_mbarrier_invalidate(bar:u32)`：8 字节对齐共享内存 barrier。
- `gpu_async_proxy_fence()`：`fence.proxy.async.shared::cta`。
- `gpu_mbarrier_expect_tx(bar:u32, bytes:u32)`：arrive 与 transaction byte 计数。
- `gpu_tma_load1d(dst:u32,map:u64,x:i32,bar:u32)`；2–5D 在 x 和 bar 间增加坐标，使用 cluster 共享写、mbarrier complete-tx。
- `gpu_mbarrier_try_wait(bar:u32,parity:u32)->bool`：循环等待对应 phase 完成。
- `gpu_tma_store1d(src:u32,map:u64,x:i32)`；2–5D 增加坐标，使用 shared→global bulk group。
- `gpu_tma_commit()` / `gpu_tma_wait()`：提交及等待全部 store group。

TensorMap 是 CUDA Driver 通过 `cuTensorMapEncodeTiled` 产生的 opaque 数据；不能自己猜测二进制布局。公开头 [vyx_cuda_tma.h](../runtime/cuda/vyx_cuda_tma.h) 提供无 Toolkit 链接依赖的 1–5D `vyx_cuda_tensor_map_encode` 简单 tiled/no swizzle/no interleave 编码器。TensorMap 必须 128B 对齐（该头内类型保证），上传到 GPU 内存并把 GPU 地址作为 map 参数传入。真正数据的 global device pointer、map、共享地址和 barrier 均须活到相关异步动作完成。

必须让少量指定线程（示例单线程）发出 copy，并让所有消费者在 barrier 与 CTA 同步完成后访问目标共享数据。普通共享内存写入在 store 前需要 async proxy fence 与合适的 CTA 同步。TMA 的 layout、tile 与 byte count 必须匹配；示例预留空间再将共享地址向上对齐 128B。禁止在等待完成前覆盖源或释放重用目标/barrier。

[设备端端到端例](../tests/cuda/arch_tma.vyx) / [宿主端对照](../tests/cuda/arch_tma.c) 通过真实 TensorMap，2D bulk load、shared 中修改、2D bulk store，检查 32 个数值及前后保护位。另包含仅编译、绝不执行的 1–5D 指令覆盖。

## tcgen05

- `gpu_tcgen05_alloc(addr:u32,columns:u32)`：给共享内存中 u32 地址槽写入 Tensor Memory 地址，需要指定完整 warp 同步执行。
- `gpu_tcgen05_relinquish()`：放弃进一步分配权；`gpu_tcgen05_dealloc(tmem:u32,columns:u32)` 释放对应列。
- `gpu_tcgen05_mma_f16(tmem:u32,a_desc:u64,b_desc:u64,idesc:u32,accumulate:u32)`；TF32 版本同签名。由一个 elected thread 发射 operation，不是 warpgroup collective。f16 kind 可通过 idesc 指定 f16/bf16，accumulate 非零计算 A*B+D，零表示 A*B。
- `gpu_tcgen05_commit(bar:u32)`：当前发射线程将此前 tcgen05 异步操作提交给 mbarrier。
- `gpu_tcgen05_load(tmem:u32)->u32` / `gpu_tcgen05_store(tmem:u32,value:u32)`：完整 warp collective，32x32b.x1，以及相应的 ld/st wait。
- `gpu_tcgen05_before_sync()` / `gpu_tcgen05_after_sync()`：Tensor Memory 异步代理与线程同步配合。

tcgen05 的共享描述符与 WGMMA 不同（例如 46–48 固定位、swizzle 编码字段不同）。Instruction descriptor 独立编码 M/N、乘数及累加数据类型。Tensor Memory 地址也不是普通 Vyx 指针，必须经分配获得。完整布局、合法分配列数、指令形状限制和 CTA 执行参与约束参考 [NVIDIA PTX ISA tcgen05](https://docs.nvidia.com/cuda/archive/12.8.0/parallel-thread-execution/index.html#tensor-memory)。 [编译例](../tests/cuda/arch_tcgen05.vyx) 验证实际 allocation、MMA、commit、load/store 和释放链的 PTX、SM100a CUBIN、UTCHMMA/LDTM/STTM 指令，不声称在 SM100 真机验证。

## 真实与离线验证

[tests/gpu_arch.py](../tests/gpu_arch.py) 默认离线，使用实际目标 CPU 构建 PTX、可用时生成 CUBIN 并检查 SASS，以及负例：拒绝在 sm_90 普通目标和 sm_120 声称 WGMMA，拒绝在 sm_120 声称 tcgen05，拒绝 SM80 TMA。指定 `--hardware` 才执行 SM120 TMA 的真实数学对照；不能在 SM120 强行执行 SM90a / SM100a CUBIN。

### 原生 Vyx 宿主 TensorMap

`DeviceBuffer<T>::tensor_map(dtype, dims, strides, tile, step)` 返回 `TensorMap<'source,'device,T>`，自动调用 CUDA 驱动创建 TensorMap，并写入一个独立的 128 字节设备分配。输入类型位宽、rank、参数向量长度以及由 byte strides 计算的最大可访问范围必须落在实际缓冲区内。无 swizzle/no interleave 的 tiled 布局维度从最快轴开始，stride 为每个高维轴的字节步长：

```vyx
var dims=Vec::<u64>::new(); dims.push(8u64); dims.push(4u64);
var strides=Vec::<u64>::new(); strides.push(32u64);
var tile=Vec::<u32>::new(); tile.push(8u32); tile.push(4u32);
var step=Vec::<u32>::new(); step.push(1u32); step.push(1u32);
let map=buffer.tensor_map(TensorMapType::U32,&dims,&strides,&tile,&step)?;
args.push(map.raw_device_arg());
// launch and explicitly synchronize, then map.free()? or ordinary RAII.
```

TensorMap 在类型层借用源 DeviceBuffer 与 Device，因此源 buffer/device 不得在 map 活着时销毁。KernelArg 保留设备身份，同一 CUDA Context 的启动检查仍生效。raw 的异步接口必须先等待设备完成再释放 map、源缓冲区和模块。 [纯 Vyx 原生宿主测试](../tests/cuda/arch_tma_host.vyx) 同时验证 PTX JIT 与匹配 CUBIN，类型及超出源分配范围的错误被拒绝，[架构回归](../tests/gpu_arch.py) 还验证提前释放源缓冲区得到编译期 "owner is borrowed"。
