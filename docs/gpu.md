# GPU 后端：原生 NVPTX、CUDA 与 Tensor Core

Vyx 的 CUDA 设备侧编译不调用 GPU。LLVM 将语言算子及 NVVM 内建降低为 PTX，必要时用 CUDA SDK 的 `ptxas` 离线汇编为 CUBIN。宿主 API [`std:cuda`](../stdlib/cuda/README.md) 在运行时动态加载 CUDA Driver。两侧使用不同 ABI、目标文件与生命周期规则。

## 项目与目标能力

```toml
[project]
name = "ops"
default = "gpu"
[dependencies]
gpu_device = "std:gpu"
[targets.gpu]
kind = "nvptx"
sources = ["kernel.vyx"]
deps = ["gpu_device"]
kernels = ["matmul"]
[platforms."nvptx64-nvidia-cuda"]
cpu = "sm_120"
toolchain_args = ["--cuda-feature=+ptx87"]
# 可选：在项目构建中同时导出真实 CUBIN（仅使用宿主离线汇编器）。
# ptxas = "ptxas"
# ptxas_args = ["--generate-line-info"]
```

```sh
vyxc build -O2 --backend gpu@nvptx64-nvidia-cuda --output-dir dist
ptxas -arch=sm_120 dist/nvptx64-nvidia-cuda/gpu/gpu.ptx -o gpu.cubin
```

`cpu` 指定 SM 计算能力；`--cuda-feature=+ptx87` 选择 PTX 8.7。SM80 可用 PTX 7.0。使用较新 PTX/SM 需要相应 LLVM、ptxas 或运行目标 Driver 支持。普通索引和 block 同步不强制新 SM；Warp 同步/投票/shuffle 使用显式 `sm_70`+（PTX 6.0+），硬件 warp `redux.sync.add` 与下面的 Tensor Core 路径使用 `sm_80`+（PTX 7.0+）。在能力不足时编译器报错，不把算子替换成不等价的 CPU 或普通乘法路径。

配置 `ptxas` 后，Vyx 在同一次 `build` 中将 `gpu.cubin` 作为明确的 companion 写入输出目录及 JSON 校验清单。必须同时指定 `cpu`；可选的 `ptxas_args` 使用单个参数形式（例如 `--maxrregcount=64`），不能通过参数改写目标架构、输入或输出路径。未配置时只生成 PTX 与头文件，仍不依赖 CUDA SDK。

`-O2`/`--llvm-opt` 同时控制设备模块与最终 bitcode 链接后的 PTX 降低。这样跨模块调用可以参与优化，共享内存地址空间保留到硬件 LDS/STS，不需要手工向 `link_args` 再传优化等级。

原生 Kernel 使用 `export "C"` 及 `void` 返回类型，清单 `kernels` 明确列出入口。PTX 及类型化 C/C++ 启动头文件一起导出，头文件支持默认流和 `vyx_gpu_launch_on_stream_<kernel>`。Vyx 宿主可以用 `std.cuda` 直接加载 PTX 或通过明确的 native-image raw 边界加载 CUBIN，并提交指定 stream。

## 设备端基本操作

| 接口 | 语义 |
| --- | --- |
| `gpu_thread_idx_x/y/z()` | Block 内各轴线程坐标（u32） |
| `gpu_block_idx_x/y/z()`、`gpu_block_dim_x/y/z()`、`gpu_grid_dim_x/y/z()` | CUDA Block/Grid 坐标及维度 |
| `gpu_global_idx_x/y/z()`、`gpu_linear_idx()`、`gpu_local_linear_idx()`、`gpu_block_linear_idx()` | 分轴及展平坐标（usize，x 轴最快变化） |
| `gpu_threads_per_block()`、`gpu_lane_id()`、`gpu_warp_size()` | Block 总线程数、Warp lane、Warp 宽度 |
| `gpu_shared::<[T;N]>()` | 每 Block、每调用点独立的静态共享数值数组，返回 `*T` |
| `gpu_dynamic_shared::<T>()` | 同 Block 动态共享内存的统一基址，返回 `*T` |
| `gpu_syncthreads()`、`gpu_syncwarp(mask)` | Block / 指定 Warp 参与集合的 barrier |
| `gpu_fence_block/device/system()` | 指定作用域的内存 fence；不能替代 barrier |
| `gpu_warp_ballot/all/any(mask, pred)` | Warp 投票 |
| `gpu_warp_shuffle_xor/up/down/index(mask,value,arg)` | 完整 32-lane Warp 交换，`u32`、`i32`、`f32` |
| `gpu_warp_reduce_add(mask,value)` | SM80+ 硬件整数加法规约（i32/u32） |
| `ptr_atomic_*` | 原生指针原子操作，支持 LLVM/NVPTX 目标的位宽与顺序 |

共享内存的元素必须是数值类型，固定数组单个分配不超过 48KiB；整个 Kernel 的实际资源上限由目标设备及 ptxas 决定。它不自动清零。动态内存由启动时的 `shared_bytes` 指定，多个动态查询返回同一基址。共享指针不可跨 Block 或在 Kernel 结束后使用；显式原始指针的越界、数据竞争及跨流资源保留由调用者保证。参与 barrier、shuffle、投票的线程必须遵守 CUDA 收敛和 mask 约束，不能在任意分支里让部分线程跳过必要的同步。`std.gpu` 对纯索引提供易用的坐标结构和方法，不将收敛操作藏起来。

```vyx
module ops;
use std.gpu;

export "C" {
    fn shared_pair(out:*u32) -> void {
        // 本 Kernel 要求一维 block={128,1,1}，输出至少 grid.x*128 个元素。
        let lane = thread_index().x as usize;
        let scratch = gpu_shared::<[u32;128]>();
        scratch[lane] = global_index().x as u32;
        gpu_syncthreads();
        out[global_index().x] = scratch[lane ^ 1];
    }
}
```

## 张量、矩阵与高级算子

定形状数据按行优先连续存储。GPU 上 shaped 运算使用目标指针 `_into` 形式；输出必须匹配编译期推导形状。下表中普通逐元素算子按展平线程编号处理元素，允许额外线程并保护边界。标量 `sigmoid`、`silu`、`gelu_tanh` 也可独立使用。

| 算子 | 结果与工作单元 |
| --- | --- |
| `add/sub/mul/div_into(out,a,b)`、`relu_into`、`fma_into` | 同输入形状；每线程一个元素 |
| `sigmoid_into`、`silu_into`、`gelu_tanh_into` | 同输入浮点形状；稳定 sigmoid，GELU 使用显式 tanh 近似 |
| `transpose_into(out,input)` | 交换最后两个轴；每线程一个元素 |
| `sum_last_into`、`max_last_into` | 最后一轴规约；每线程一行；vector→标量，matrix→vector，rank3 tensor→matrix，更高 rank→tensor |
| `matmul_into(out,a,b)` | 普通矩阵或批量矩阵乘，不静默降低乘数精度；每线程一输出元素 |
| `softmax_into(out,x)` | 稳定最后轴 Softmax；每线程一行 |
| `softmax_warp_into(out,x)` | f32 Warp 协作 Softmax；每 Warp 一行，规约顺序显式不同 |
| `layer_norm_warp_into(out,x,gamma,beta,epsilon)` | f32、最后轴，二次扫描计算方差；每 Warp 一行 |
| `rms_norm_warp_into(out,x,gamma,epsilon)` | f32、最后轴，不中心化；每 Warp 一行 |

归一化的 gamma/beta 为最后一轴长度对应的 `vector<f32,C>`，epsilon 是统一的正有限 f32。Warp 算子要求每 Block 线程总数是 32 的倍数，错误几何会在 device 端 trap，不能悄悄遗漏部分 lane。Softmax 与归一化使用行内分段的 Warp shuffle reduction，宽度不要求是 32 的倍数。它们不是跨整个 grid 的隐式 barrier；多个存在依赖关系的算子应分别启动 Kernel 或明确实现融合。

也可直接导入 `std.math` 的 `Matrix<T,R,C>` / `Vector<T,N>` 类型，
使用带显式目标借用的标准方法；它们在设备全局缓冲区上调用同一套真实
算子，主机值方法不被伪装为设备执行。新增原生 `dot_last_into`、
`min_last_into`、`mean_last_into`、`norm_last_into`、
`normalize_last_into`、`abs_each_into`、`sqrt_each_into` 与
`rem_into`，带形状/精度验证。标准库还提供 matvec、outer 和
实际 CUDA libdevice 的三角、指数、对数等 28 组 f32/f64 逐元素数学。
原生 linker 从 CUDA_PATH/CUDA_HOME 或显式 VYX_CUDA_LIBDEVICE
发现用户已安装的 libdevice 并将其真实内容纳入链接缓存，缺失的实际
可达 __nv_* 符号会给出明确错误。显式 kernel 列表构成最终设备调用图：
保留实际可达函数、全局和元数据引用，剔除无关的宿主库函数（包括 O0），
不会遮蔽真实可达的未定义设备符号。详见 [std.math](../stdlib/math/README.md)。
## Tensor Core：显式混合精度矩阵乘

```vyx
module ops;

export "C" {
    fn matmul(out:*matrix<f32,17,13>, a:*matrix<f32,17,19>, b:*matrix<f32,19,13>) -> void {
        matmul_tf32_into(out, a, b);
    }
}
```

三个显式 Tensor Core 路径均接受 f32 输入矩阵/批量矩阵及 f32 输出；它们在设备寄存器中将乘数降为指定精度，进行 f32 累加。当前 `matmul_fp16_into` 与 `matmul_bf16_into` 不代表 Vyx 已拥有可用的普通 `f16`/`bf16` 标量类型，也不代表显存本身是 16 位存储。

| 调用 | 实际 PTX MMA 指令 | 转换 |
| --- | --- | --- |
| `matmul_tf32_into` | `mma.sync.aligned.m16n8k8.row.col.f32.tf32.tf32.f32` | TF32 round-nearest-ties-away |
| `matmul_fp16_into` | `mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32` | FP16 RN-even |
| `matmul_bf16_into` | `mma.sync.aligned.m16n8k16.row.col.f32.bf16.bf16.f32` | BF16 RN-even |

每完整 Warp 负责一个 16×8 输出 tile；TF32 的 K 步长为 8，FP16/BF16 为 16。非整块尺寸（如 17×19 与 19×13）会在输入边缘对缺失元素填零，并对输出边缘进行边界保护。批量维度必须相同，输入 K 维必须一致，dtype 与输出不满足约束时编译失败。目标 SM 必须至少为 80。

计算发射几何：`tiles = batch * ceil(M/16) * ceil(N/8)`；例如四 Warp、128 线程一 Block 时，`grid.x = ceil(tiles/4)`、`block.x=128`。支持 3D Grid/Block 的等价线性展开，但 Block 的线程总数仍须是 32 的倍数。额外 Warp 会安全退出；启动数量不足仍和普通 CUDA Kernel 一样只计算覆盖到的结果。输入输出不得不安全地重叠，Tensor Core 的低精度结果不能当作无损 FP32 matmul。

上述碎片布局依据 [NVIDIA PTX ISA 8.7](https://docs.nvidia.com/cuda/archive/12.8.0/parallel-thread-execution/index.html) 的 m16n8k8、m16n8k16 矩阵分片说明。实现生成真实 MMA 和离线 SASS HMMA，并不将架构标志或标量乘法误称为 Tensor Core。为避免 LLVM 各版本对 MMA intrinsic 默认属性的差异，Vyx 在优化前明确标注收敛调用及其直接调用链，在链接时也保留 call-site `convergent` 属性；这不替代用户对自定义 Warp 分支与参与 mask 的约束。尚不承诺自动 cuBLAS 调度及全架构最优性能。下面介绍显式 FP8、架构专属硬件接口与注意力流水。


### Fused MMA：D = A×B + C

`mma_tf32_into(out,a,b,c)`、`mma_fp16_into`、`mma_bf16_into`
以及与所有 FP8 matmul 格式一一对应的 `mma_fp8_..._into`（包括 packed）
以实际 C 的分布式 f32 碎片作为第一条硬件 MMA 的累加输入，经过逐 K tile
累加后写 D。非整 M/N/K、批维度和边界零加载与原 matmul 路径相同。
C 的 dtype 和维数必须与 D 完全一致；不采用标量后加或额外 Kernel。
原 matmul 各显式精度版本仍用零累加初值，不受影响。
## FP8 Tensor Core 与实际显存编码

SM89+、PTX8.4+ 的 FP8 MMA 使用真实 `mma.sync.aligned.m16n8k32.row.col.f32.<A>.<B>.f32`。四种格式组合均支持 f32 输入在硬件中 RN-even 饱和量化，以及每元素占一字节的 u8 FP8 原始编码输入：

| A/B | f32 输入、设备内量化 | u8 编码输入 |
|---|---|---|
| E4M3/E4M3 | `matmul_fp8_e4m3_into` | `matmul_fp8_e4m3_packed_into` |
| E5M2/E5M2 | `matmul_fp8_e5m2_into` | `matmul_fp8_e5m2_packed_into` |
| E4M3/E5M2 | `matmul_fp8_e4m3_e5m2_into` | `matmul_fp8_e4m3_e5m2_packed_into` |
| E5M2/E4M3 | `matmul_fp8_e5m2_e4m3_into` | `matmul_fp8_e5m2_e4m3_packed_into` |

均以 f32 累加、输出；每 warp 一个 16×8 tile，K 步长 32，batch 和非整块尺寸有保护。设备编码/解码 `gpu_fp8_e4m3_encode/decode`、`gpu_fp8_e5m2_encode/decode`（SM89+ PTX8.1+）使用实际 FP8 硬件转换。u8 是明确的 bit representation，不是普通整数乘法；FP8 精度损失必须单独和未量化 f32 参考比较。当前 API 不含 block-scaled MXFP8、自动 scaling、native f8 标量及通用 strided 布局。

```vyx
module fp8_ops;
export "C" {
    fn gemm(o:*matrix<f32,17,13>,a:*matrix<u8,17,35>,b:*matrix<u8,35,13>)->void {
        matmul_fp8_e4m3_e5m2_packed_into(o,a,b);
    }
}
```

[FP8 回归](../tests/gpu_fp8.py) 检查真实 PTX/CUBIN/SASS QMMA、独立 CPU 参考、边界及架构/类型诊断。

## WGMMA、TMA 与 Blackwell tcgen05

[架构专属原生 GPU API](gpu_arch.md) 说明 SM90a WGMMA、tcgen05 以及 SM90+ Tensor Memory Accelerator 的原生指令、共享/张量内存、收敛及 mbarrier/proxy 同步。架构后缀具有实际能力意义，不允许数字更大的 SM120 误闯 SM90a WGMMA/SM100a tcgen05。TMA TensorMap 由 CUDA driver 编码，[CUDA 标准库](../stdlib/cuda/README.md) 保留原始缓冲区借用和布局检查；CUDA bundle 额外导出 `vyx_cuda_tma.h`。

## FlashAttention 与多级硬件流水

[std.gpu_attention](../stdlib/gpu_attention/README.md) 提供 FP32 online forward 和显式 FP16 QK、PV Tensor Core forward（f32 累加和在线归一化），逐块处理，无完整 Q×K 分数矩阵。支持 batch、ragged、causal、任意 byte mask、全屏蔽行。硬件 `gpu_cp_async_4(dst,src,valid_bytes)`、`gpu_cp_async_commit()`、`gpu_cp_async_wait_0/1/2/3()` 提供实际共享内存异步搬运和等待队列；0 valid bytes 零填充；caller 必须确保 dst shared、src global、收敛和完成顺序。FP32 与 TC 都支持 1–3 级 ring；TC 复用已消费 K tile 作为 probability scratch，D128 三阶段最大 49152 bytes。`gpu_pack_f16`、`gpu_mma_f16`、`gpu_f16_round` 是低层 warp 编程接口。尚不包含 backward、dropout、GQA 或分页 KV cache，不宣称完整 FlashAttention-2/3 性能复刻。

## 自动算子调优

[std.cuda 自动调优](../stdlib/cuda/README.md) 以实际 CUDA Events 测试并选择候选：完整输出数值阈值、非有限值和 ABI 合格后，预热、轮转采样、中位数排名并重新执行/验证胜者。Attention 自动生成 FP32 1–3 stages，以及显式传入混合精度 kernel 符号才启用的 TC direct/1–3 stages，按真实 DeviceInfo 校验 shared 容量。不默默改变精度，不宣称全局最优或跨设备复用同一选择。

## 验证方式

`build.gpu_foundation` 默认是 headless 回归：运行 CPU 的形状算子与 30 组分片数学参考、检查 SM/dtype/shape 负例、在工具可用时用 ptxas 验证真实 CUBIN 与 cuobjdump 检查 HMMA/warp/barrier SASS，并编译 CUDA 数值对照程序但不运行它。指定 `tests/gpu_foundation.py` 的 `--hardware` 参数才会加载真实 CUDA Driver，执行 Tensor Core、Warp、shared、激活、归一化和边界保护数值检查。真机测试验证基础 SM80 PTX 的前向 JIT，以及构建工具支持时实际设备 SM 所对应的 PTX JIT 和离线 CUBIN；不会尝试加载不同硬件架构的 CUBIN。每种混合精度同时对照独立 CPU 量化参考与未量化 f32 输入参考，报告最大绝对误差、精确输入与舍入中点测试、逐元素位模式、非有限值和双侧/尾部哨兵。整个 CTest CUDA 硬件测试也默认关闭，只有在明确配置 `-DVYX_RUN_CUDA_HARDWARE_TESTS=ON` 时才会执行 GPU。在运行真实 GPU 测试前应确保 GPU 有足够资源。

宿主资源生命周期与模拟驱动检查见 [`std:cuda`](../stdlib/cuda/README.md) 与 [host API 回归](../tests/cuda_host_api.py)。

真实数值对照程序 [foundation.c](../tests/cuda/foundation.c) 默认加载生成头文件中的 PTX；若提供一个匹配实际 GPU SM 的 CUBIN 文件路径，则直接加载并验证该离线机器码产物。这两种真实设备执行方式都必须显式启动，不属于 headless 测试。


`--artifact-dir` 可指定一个新目录保留 PTX/CUBIN、SHA 清单、硬件日志和逐元素结果，程序将比较同架构 PTX/CUBIN 的输出位模式及最大数值差。匹配 CUBIN 时还运行 [Vyx 原生宿主数值对照](../tests/cuda/hardware_host.vyx)，验证真实驱动上的类型化缓冲区、页锁定异步传输、双 stream/event 依赖、CUDA Graph 捕获/重复执行及取消、ABI 宽度/参数个数诊断和显式资源销毁；headless 测试仅编译该宿主程序。新增 `build.gpu_fp8`、`build.gpu_arch`、`build.gpu_attention`、`build.gpu_autotune` 同样默认离线；在匹配设备上显式 `-DVYX_RUN_CUDA_HARDWARE_TESTS=ON -DVYX_CUDA_HARDWARE_ARCH=sm_120` 启用专项硬件验收。

可选真实设备访存/同步检查，例如在保留的 `sm_120` 验收目录执行（仅调用与实际硬件匹配的 CUBIN）：

```powershell
compute-sanitizer --tool memcheck --report-api-errors no --padding 32 --error-exitcode 86 .\device_client.exe
compute-sanitizer --tool memcheck --report-api-errors no --padding 32 --error-exitcode 86 .\device_client.exe .\dist\nvptx64-nvidia-cuda\gpu\gpu.cubin
compute-sanitizer --tool synccheck --error-exitcode 86 .\device_client.exe .\dist\nvptx64-nvidia-cuda\gpu\gpu.cubin
compute-sanitizer --tool racecheck --error-exitcode 86 .\device_client.exe .\dist\nvptx64-nvidia-cuda\gpu\gpu.cubin
compute-sanitizer --tool initcheck --error-exitcode 86 .\device_client.exe .\dist\nvptx64-nvidia-cuda\gpu\gpu.cubin
```

CUDA ABI 的参数个数验证会主动查询第一个不存在的参数，正常收到 `CUDA_ERROR_INVALID_VALUE`；默认 memcheck 将这种预期的 API 返回值也计作 API 错误。设备访存检查使用 `--report-api-errors no` 排除 API 返回码计数，但不关闭设备访问检查；oracle 仍逐一检查 API 调用状态和参数布局，异常会导致非零退出码。共享内存竞争、同步及未初始化读取检查独立执行。