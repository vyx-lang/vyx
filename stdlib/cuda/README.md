# `std:cuda` — native Vyx CUDA host API

这是 CUDA 驱动 API 的宿主封装；不需要在构建机安装 CUDA 头文件或链接 CUDA 导入库。运行时仅从 Windows 系统目录加载 `nvcuda.dll`，或在 Linux 加载 `libcuda.so.1`。没有兼容驱动返回 `CudaError { code: -1 }`，不把设备不存在和 API 缺失伪装为成功。此包不是设备端 kernel 库，请仅添加到宿主目标的 `deps`。

```toml
[dependencies]
cuda = "std:cuda"
collections = "std:collections"

[targets.app]
sources = ["app.vyx"]
deps = ["cuda", "collections"]
```

## 显存、Kernel 和 Stream

```vyx
module app;
use std.cuda;
use std.collections;

fn launch(ptx: &str) -> Result<(),CudaError> {
    let device = Device::open(0)?;
    let info = device.info()?;
    if (!info.supports_sm(8,0)) { return Err(CudaError { code: -4 }); }
    var out = device.allocate::<f32>(128)?;
    var input = Vec::<f32>::new(); input.resize(128,1.0);
    out.upload(&input)?;
    let image = device.load_ptx(ptx)?;
    let stream = device.stream()?;
    let block = Dim3 { x:128, y:1, z:1 };
    let grid = Dim3::linear(out.len(),block.x)?;
    var args = Vec::<KernelArg>::new();
    args.push(out.raw_device_arg());
    args.push(KernelArg::u32_value(128));
    image.launch_on_raw(&stream,"kernel",grid,block,&args)?;
    stream.synchronize()?;
    out.download(&mut input)?;
    return Ok(());
}
```

`Device` 独占驱动主上下文引用；`DeviceBuffer<'d,T>`、`PinnedBuffer<'d,T>`、`Module<'d>`、`Stream<'d>`、`Event<'d>`、`Graph<'d>`、`GraphExec<'d>` 都借用它，不可复制或先于上下文使用。资源析构调用对应 CUDA 销毁函数；`Device::close`、`DeviceBuffer::free`、`PinnedBuffer::free`、`Module::unload`、`Stream::close`、`Event::close`、`Graph::close`、`GraphExec::close` 可显式观察销毁错误。资源未用完前应先显式等待对应 CUDA stream/event，再销毁。CUDA 驱动自身的显存释放、模块卸载和主上下文释放可能等待已提交作业；Vyx 不额外插入隐式同步。

`DeviceBuffer<T>` 仅接受 `CudaPod`，内建实现覆盖整数 u8/i8/u16/i16/u32/i32/u64/i64、f32/f64。自行实现必须保证所有位模式有效、主机和设备布局一致，且不含主机引用、指针或资源拥有者。分配溢出、零大小和越界传输均被检查；`upload/download` 使用调用者现有 `Vec<T>` 的实际长度，不臆测容量；`copy_from` 检查同一 device 和相同长度。Pinned buffer 由 CPU 清零初始化，`get/set` 有边界检查。

`launch_raw`、`launch_on_raw` 及 `raw_device_arg` 明确属于 CUDA 异步 FFI 边界：caller 必须保留模块、实际 device buffer 和 stream，确保输出/输入范围不竞争，直到同步或事件确认完成。不要在捕获期间调用同步版本。`launch_and_wait` 是明确命名的同步提交方法；不替代 kernel 本身的有效性约束。native launch 通过 `cuFuncGetParamInfo` 检查每个标量参数的 ABI 位宽、偏移和实际数量；驱动缺少该能力时返回 -4。它不能验证相同位宽参数的高级语义，例如整数与浮点、设备指针指向的数组长度。C/C++ 生成的 PTX 头文件仍可使用已知签名的 `vyx_<target>_launch_<kernel>`，并提供 `vyx_<target>_launch_on_stream_<kernel>`（在 `shared_bytes` 参数之后传入明确的 `stream`）。

## Streams、Events、Graphs

`Device::stream()` 默认创建 CUDA non-blocking stream。`Stream::ready`/`Event::ready` 将 `CUDA_ERROR_NOT_READY` 映射为 `Ok(false)`，不吞掉其他错误。Events 可以选择禁用 timing，`record`、`record_default`、`synchronize` 和 `elapsed_ms` 均直接调用 driver；`wait_event` 只在设备执行队列上建立依赖，不阻塞调用线程。

`DeviceBuffer::upload_async_raw`、`download_async_raw` 使用 `Device::pinned` 分配的页锁定 host 内存，`copy_async_raw` 用于 D2D。必须在访问 host/设备相关内存、销毁资源之前等待该 stream 完成，API 不额外调用同步。普通 `zero`、`copy_from` 等使用 CUDA 默认流的 Driver API，混用 non-blocking stream 时必须显式建立依赖或同步，不能假定默认流与其他流自动协调。

```vyx
var stream = device.stream()?;
stream.begin_capture_raw(CaptureMode::ThreadLocal)?;
image.launch_on_raw(&stream,"kernel",grid,block,&args)?;
let graph = device.end_capture_raw(&mut stream)?;
let execution = device.instantiate_graph(&graph)?;
execution.launch_raw(&stream)?;
stream.synchronize()?;
```

Graph 与可执行 Graph 的生命周期独立、均绑定 Device，而非长期借用 Stream。捕获可保留 kernel/数据地址，所以实际资源必须维持到最后一次执行完成。`Stream::cancel_capture` 显式结束并丢弃捕获结果，返回原始 CUDA 错误；`Stream` 析构中未结束的捕获也会被终止并销毁生成的 Graph，而不会提交捕获内容。支持的 API 能力取决于实际 Driver 符号组，可由 `device.features()` 判断，不使用 GPU 型号硬编码。`supports_sm(major,minor)` 仅判断最低数字 compute capability，不声称检测 `sm_*a` 专属指令。

## C ABI 与测试

`runtime/cuda/vyx_cuda.h` 统一服务于 SDK C/C++ 生成器及 `std.cuda`。可用 `vyx_cuda_device_open` 打开无默认模块的上下文，按需 `vyx_cuda_load_image`/`vyx_cuda_unload_image` 加载 PTX/CUBIN/FATBIN。原有 `vyx_cuda_open`/`vyx_cuda_launch` 默认模块 API 保持有效；`vyx_cuda_launch_stream`/`vyx_cuda_launch_module_stream` 是流和模块显式版本。

`tests/cuda_host_api.py` 运行纯 CPU 注入式假驱动测试，再编译并链接完整的 native Vyx API 示例。真实标准库构建只执行维度和无效设备 ordinal 的预检；再用独立测试包仅替换 driver open 函数，运行完整 native Vyx API 流程并检查资源析构、调度次数及上下文 push/pop 对称。还验证错误的上下文所有权和不合法数据类型在编译期被拒绝。整个测试不加载真实 CUDA driver 或运行 GPU 计算。真机正确性和性能需要另行进行 CUDA 数值测试。

通过 `tests/gpu_foundation.py --hardware` 和实际架构相符的 CUBIN，另有 [Vyx 真机数值测试](../../tests/cuda/hardware_host.vyx) 对 PTX JIT 和 CUBIN 逐一执行相同宿主 API 流程，检查同步、异步 H2D/D2D/D2H，跨 stream/event 依赖、Graph 重放及取消、ABI 错误拒绝和资源显式关闭。不会默认执行真机测试。

## 自动调优和数值闸门

`attention_tune_candidates` 从实际形状、设备和显存容量自动生成 FP32 1–3 stages；只有额外传入显式 FP16 kernel 符号时才纳入 TC direct/1–3 stages。Kernel ABI 见 [GPU Attention](../gpu_attention/README.md)。`autotune_f32` 接收等价候选列表与独立 CPU/可信参考，要求候选幂等、完整写出目标、输入只读。它先以 NaN 填充 output，拒绝遗漏写入、超出绝对/相对容差和参数 ABI 不合格的候选；不会吞掉 CUDA 非法访问或上下文错误。

```vyx
let candidates=attention_tune_candidates(&out,&q,&k,&v,None,shape,"attention","attention_tc","attention_tc_staged")?;
let options=TuneOptions{warmup:2,iterations:6,rounds:5,absolute:0.0002,relative:0.0002};
let plan=autotune_f32(&device,&image,&mut out,&reference,&candidates,options)?;
let chosen=candidates.at(plan.selected);
```

测时使用实际 GPU Events，预热、轮转、每轮多次发射、中位数排名；最后执行并核对胜者，返回时 output 已是胜者的结果。报告每个候选 `status`：0通过，-2几何/容量非法，-3 ABI不匹配，-4能力不支持，-6数值闸门失败；还包含 nonfinite 数量、max_abs_error、median_ms。调用者应保留所有参数资源至函数返回，并按设备、模块、形状与精度策略复用计划；不自动跨设备/模块缓存。真实测试 [gpu_autotune.py](../../tests/gpu_autotune.py) 比较七个注意力候选，并拒绝错误 ABI、部分未写入的 NaN 和完整写出但数值错误的候选，默认仅编译。
