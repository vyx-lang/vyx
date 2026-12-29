# std:cacao

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_cacao_api.vyx)

[原生声明](native/bindings.vyx) 随包发布，[构建脚本](build/prepare.cmake)按所选 SDK 准备契约。当前图形包的目标配置只覆盖 Windows 和 Linux。编译器的 macOS SDK 不包含 macOS 图形后端。

在 `Vyx.toml` 的 `[dependencies]` 加上 `graphics = "std:cacao"`，在目标的 `deps` 加入 `"graphics"`。导入 `use std.cacao;` 即可按 [Cacao 的 C++ 接口](https://github.com/NGLSG/Cacao/blob/f1e1a0e2a5d6a21cff458a1b4b0b51815c62849f/include/Cacao.hpp) 使用实例、设备、资源和命令。需要直接操作 `Vec` 和 `Dict` 时加上 `std:collections` 依赖并导入 `std.collections`。

## 运行三角形

在 [examples/cacao-triangle](../../examples/cacao-triangle) 目录中执行以下命令。

| 命令 | 结果 |
| --- | --- |
| `vyxc run --target window` | Windows 窗口中绘制三角形，关闭窗口后退出 |
| `vyxc run --target window -- --once` | Windows 隐藏窗口提交并呈现一帧，随后退出 |
| `vyxc run` | 离屏绘制，写出 800 × 600 的 `triangle.png` |

[窗口示例](../../examples/cacao-triangle/window.vyx) 使用 `std.cacao`。窗口和消息循环单独放在 [win32.vyx](../../examples/cacao-triangle/win32.vyx)。下面的函数展示如何按 Cacao 的调用顺序创建管线。两个着色器入口来自 [triangle.slang](../../examples/cacao-triangle/triangle.slang)。

```vyx
use std.cacao;

fn triangle(ctx: &EasyContext) -> Result<GraphicsPipeline,CacaoError> {
    let backend = ctx.instance.GetType()?;
    let entry = if (backend == BackendType::Vulkan) { "mainVulkanVS" } else { "mainVS" };
    let vs = ctx.LoadShader("triangle.slang",entry,ShaderStage::Vertex)?;
    let ps = ctx.LoadShader("triangle.slang","mainPS",ShaderStage::Fragment)?;
    let layout = if (backend == BackendType::DirectX11) {
        PipelineLayout::new()?
    } else {
        ctx.device.CreatePipelineLayout(&PipelineLayoutCreateInfo::new())?
    };
    var builder = GraphicsPipelineBuilder::new();
    builder.AddShader(&vs).AddShader(&ps).SetLayout(&layout);
    builder.SetCullMode(CullMode::None).SetDepthTest(false,false);
    builder.AddColorFormat(ctx.swapchain.GetFormat()?).AddColorAttachmentDefault();
    return ctx.device.CreateGraphicsPipeline(builder.Build());
}
```

要自己管理交换链和同步，可直接调用 `Instance::Create`、`EnumerateAdapters`、`CreateSurface`、`CreateDevice`、`GetQueue`、`CreateSwapchain`、`AcquireNextImage`、`Submit` 和 `Present`。参见 [EasyContext 实现](api/easy.vyx) 和 [五后端直接调用测试](../../tests/stdlib_cacao_api.vyx)。

## 康奈尔盒路径追踪

[Win32 示例](../../examples/cornell-box/README.md) 使用 Vulkan 计算管线追踪漫反射光路。每次调度后，[渲染器](../../examples/cornell-box/renderer.vyx) 通过内存屏障让片元着色器读取同一个累积缓冲区。按 S 时才[复制到主机](../../examples/cornell-box/capture.vyx)。在示例目录运行 `vyxc run --locked -O2` 打开窗口，或用 `vyxc run --locked -O2 -- --render --size 512 --spp 1024` 验证文件输出。

## 声明与类型

| 上游接口 | Vyx 源码 |
| --- | --- |
| 实例、适配器、特性、队列请求、设备工厂 | [Instance](api/instance.vyx)、[Adapter](api/adapter.vyx)、[Device](api/device.vyx) |
| 配置、九种 Builder 和帧循环 | [Builders](api/builders.vyx)、[EasyContext](api/easy.vyx) |
| 窗口句柄、表面、呈现、队列、同步、时间线信号量 | [平台定义](api/platform)、[Surface](api/surface.vyx)、[Swapchain](api/swapchain.vyx)、[Queue](api/queue.vyx)、[Synchronization](api/synchronization.vyx) |
| 格式、资源、视图和上传 | [Core](api/core.vyx)、[Buffer](api/buffer.vyx)、[Texture](api/texture.vyx)、[Sampler](api/sampler.vyx)、[StagingBufferPool](api/staging.vyx) |
| 着色器编译、反射、定义和库 | [ShaderCompiler](api/shader_compiler.vyx)、[ShaderModule](api/shader_module.vyx) |
| 描述符布局、分配及批量更新 | [DescriptorSetLayout](api/descriptor_layout.vyx)、[DescriptorPool](api/descriptor_pool.vyx)、[DescriptorSet](api/descriptor_set.vyx) |
| 图形、计算、光追管线和缓存 | [Pipeline](api/pipeline.vyx)、[PipelineLayout](api/pipeline_layout.vyx)、[管线状态](api/pipeline_states.vyx) |
| 多颜色附件、深度、模板、间接绘制、推送常量、屏障、复制和查询 | [CommandBufferEncoder](api/commands.vyx)、[Barrier](api/barrier.vyx)、[QueryPool](api/query_pool.vyx) |
| 加速结构、着色器绑定表 | [RayTracing](api/ray_tracing.vyx) |
| GPU 分析、无绑定描述符、稀疏纹理、可变着色率 | [扩展 SDK](api/platform/extended.vyx) |

- 方法名、大小写和字段名跟随上游。小写 `type` 在 Vyx 中是关键字，使用 `kind`。交换链的 `Cacao::Result` 对应 `SwapchainResult`。枚举有独立类型，标志可以写成 `TextureUsageFlags::ColorAttachment | TextureUsageFlags::TransferSrc`。
- 描述符可用 `::new()` 初始化后逐字段赋值。Builder 的设置方法返回可变借用，`Build()` 借用内部描述符。也可以直接写 `device.CreateTexture(&builder)?`。手动创建时，`DeviceCreateInfo::new()` 的队列列表为空，需要显式添加 `QueueRequest`。
- C++ 的共享资源由对应的 Vyx 对象持有。普通赋值移动，`clone()` 增加共享引用，最后一个所有者离开作用域时释放。可空的描述符字段用 `Option`，例如 `color.Texture = Some(target.clone());`。文本、列表和着色器宏分别用 `String`、`Vec<T>` 和 `ShaderDefines`。输出参数用 `&mut`。
- 原生成员返回 `Result<T,CacaoError>`。异常对应 `-3`，空共享指针对应 `-4`。应按适配器能力和返回值决定是否使用可选特性。句柄、操作系统指针和映射地址的有效期由调用者维护。使用 `Buffer.Write(&value,offset)` 或 `Buffer.Write(&values,offset)` 写入可复制值或向量后，按后端要求刷新并解除映射。
- `queue.Submit(&cmd)?` 借用命令缓冲区。调用者保留录制所引用的资源，直到 GPU 完成使用。提交后按上游的队列和同步语义决定何时复用或释放。示例为简明起见逐帧等待。`ExecuteNative` 的闭包可能延迟执行，须持有自己的捕获或仅借用静态值。
- `ShaderCompiler::CreateLayoutsFromReflection(&stages)` 由 Cacao 按集合号和绑定号合并多阶段反射。同一槽位保留类型和数量，阶段标志按位合并。

## 平台和 SDK 差异

- Windows 使用 `NativeWindowHandle { hWnd, hInst }`。D3D11 允许直接取得原生设备、立即上下文和纹理。`Queue.Submit(&cmd, &sync, frame)` 在原生队列中结束帧查询，首次等待未提交的帧可直接返回。`EasyContext` 自动处理提交，调用者无需另调 `SignalFrame`。其设备工厂不提供独立管线布局，可用 `PipelineLayout::new()?` 构造 Cacao 的基类布局。
- SDK 导出 `GLSurface` 时，`Surface` 提供 `MakeCurrent`、`SwapBuffers` 和 `GetNativeHDC`。只有 Windows 的 WGL 上下文提供 HDC，其他平台返回空指针。先创建表面再查询 GL 能力。
- Linux 发布包使用 Xlib，窗口字段为 `x11Display/x11Window`。自建 SDK 可用 `VYX_CACAO_WSI=xcb`、`xlib` 或 `wayland` 选择与库一致的布局。XCB 对应 `xcbConnection/xcbWindow`，Wayland 对应 `wlDisplay/wlSurface`。
- Android 的 `NativeWindowHandle { aNativeWindow: window }` 接受 `ANativeWindow*` 的 `rawptr`。调用方持有原生窗口，在表面及相关资源释放后再释放窗口。
- `StagingBufferPool::Create` 只在动态库导出该工厂时发布。扩展 SDK 的 `Device.h` 包含 `CreateGPUProfiler` 时发布扩展接口和 `DeviceLimits.timestampPeriodNs`。默认发布包已包含[扩展接口](api/platform/extended.vyx)。更换 SDK 时，头文件、动态库和 Slang 依赖须来自对应构建。
- 这里映射 Cacao 的公共图形接口。内部后端实现类、C++ 智能指针和流模板无需在 Vyx 程序中声明。

## 原有离屏接口

原来导入 `std.cacao` 使用 `Device::open`、`render_target`、`read_rgba8` 的程序改用 `use std.cacao.offscreen;`，包名依旧是 `std:cacao`。以下接口和借用规则适用于 [PNG 示例](../../examples/cacao-triangle/main.vyx) 和 `std.cacao.offscreen`。

### 接口索引

| 操作 | Vyx 接口与签名 |
| --- | --- |
| 枚举适配器、查询能力、请求队列 | [Instance、Adapter、Device](offscreen/device.vyx) |
| 选择格式、着色器阶段、用途和状态转换 | [枚举和标志](offscreen/types.vyx) |
| 创建缓冲区、映射和上传 | [BufferCreateInfo、Buffer、MappedBuffer](offscreen/buffer.vyx) |
| 创建二维纹理、读写管线缓存 | [TextureCreateInfo、Texture、PipelineCache](offscreen/render.vyx) |
| 编译 Slang、设置顶点输入、拓扑、剔除和颜色格式 | [ShaderCompiler、PipelineLayout、GraphicsPipeline](offscreen/pipeline.vyx) |
| 分配和写入描述符集 | [DescriptorSetLayout、DescriptorPool、DescriptorSet、TextureView](offscreen/descriptors.vyx) |
| 录制、提交和等待 | [CommandBufferEncoder、Queue](offscreen/encoder.vyx) |
| 设置颜色附件、加载和存储、视口及裁剪 | [RenderingInfo、Viewport、Rect2D](offscreen/drawing.vyx) |
| 复制缓冲区、绑定顶点和索引、按索引绘制 | [CopyBuffer、BindVertexBuffer、BindIndexBuffer、DrawIndexed](offscreen/buffer_commands.vyx) |
| 绑定描述符集、调度计算 | [ComputePipeline、BindDescriptorSets、BindComputeDescriptorSets、Dispatch](offscreen/compute.vyx) |
| 指定同步阶段和资源状态 | [PipelineBarrier、MemoryBarrier、TextureBarrier](offscreen/barriers.vyx) |

`InstanceCreateInfo` 持有应用名称和特性列表，`DeviceCreateInfo` 持有队列请求和设备特性列表。默认请求一个图形队列。适配器可在创建设备前调用 `QueryLimits()`、`IsFeatureSupported(feature)` 和 `FindQueueFamilyIndex(kind)`。可用 `BackendType`、`AdapterType`、`AdapterProperties` 引用对应的 `Backend`、`AdapterKind`、`AdapterInfo`。配置用 Vyx 记录、枚举和 `Vec`，字符串使用 `String` 或 `&str`。原生枚举编码和指针转换留在包内。

### 所有权与同步

- `Begin()` 后可以执行复制、屏障和计算指令。绘制放在 `BeginRendering()` 和 `EndRendering()` 之间。调用 `End()` 后，`queue.Submit(cmd)?` 消费编码器，命令中引用的管线、纹理、缓冲区、描述符集随命令保留。显式提交不在 Vyx 层自动等待。使用同一个 `queue` 调用 `WaitIdle()?` 再读回。队列离开作用域时也会等待尚未回收的命令。Vulkan 后端按 Cacao 的命令池约束向图形队列提交。
- `CreateBuffer(&info)` 按描述符直接分配，读取前请先初始化要用的字节。用途可以组合，例如 `BufferUsageFlags::TransferDst | BufferUsageFlags::IndexBuffer`。CPU 可访问的缓冲区用 `var m = buffer.Map()?;` 独占借用，在映射上调用 `read`、`write`、`Flush` 和 `Unmap`。作用域退出会自动解除仍有效的映射。显式 `CopyBuffer` 由调用者指定同步，WebGPU 的偏移与长度须按 4 字节对齐。参见[传输和映射示例](../../tests/stdlib_cacao_buffer.vyx)。
- `RenderingInfo::new` 默认清屏并保存结果。要保留已绘制的内容，保持颜色附件布局并将 `color_attachment.load_op` 设为 `AttachmentLoadOp::Load`。从 `Undefined` 转换会丢弃原内容。使用 `Viewport::for_target` 或具有正宽高的 `Viewport`；后端负责统一坐标，不需要自行翻转，也不要传负高度。参见[索引绘制](../../tests/stdlib_cacao_render.vyx)。
- 描述符集按布局写入全部槽位，调用 `Update()` 后绑定。录制命令引用该集期间不可改写。当前每次绑定一个集，`first` 是它在管线布局中的序号。着色器可见性可以写作 `ShaderStage::Vertex | ShaderStage::Fragment`。计算着色器读回使用显式的图形到计算、计算到主机屏障，见 [graphics_readback.vyx](offscreen/graphics_readback.vyx)。
- 同一设备、队列和关联资源应在创建线程上操作。每个队列对象跟踪自己的提交。多次 `GetQueue` 取得的对象可能引用同一原生队列，可用主接口 `std.cacao.Queue.SameQueue(&other)?` 比较。`EasyContext.WaitIdle()?` 等待图形和独立呈现队列；它也在析构时尝试排空队列。不需要每帧插入全队列同步。

### 快捷写法

```toml
[project]
name = "triangle"
default = "app"

[dependencies]
graphics = "std:cacao"

[targets.app]
kind = "exe"
sources = ["main.vyx"]
deps = ["graphics"]
```

将[三角形着色器](../../tests/cacao/triangle.slang)放在运行目录，保存下列程序为 `main.vyx`，在项目目录中执行 `vyxc run`。程序创建离屏纹理，绘制一个彩色三角形，等待 GPU 完成后退出。没有窗口。此例需要 Vulkan。

```vyx
module triangle;
use std.cacao.offscreen;

fn render() -> Result<(),CacaoError> {
    let gpu = Device::open(Backend::Vulkan)?;
    var target = gpu.render_target(96, 64)?;
    let pipeline = gpu.graphics_pipeline("triangle.slang", "mainVulkanVS")?;
    target.draw(&pipeline, 3, [0.0, 0.0, 0.0, 1.0])?;
    return Ok(());
}

fn report(error: CacaoError) -> i32 {
    print(error.message.as_str());
    return 1;
}

fn main() -> i32 {
    return match render() { case Ok(_) => 0, case Err(e) => report(e) };
}
```

在 `draw` 或 `clear` 之后，五个后端都能调用 `let pixels = target.read_rgba8()?;`。返回的 `Vec<u8>` 每行连续存放 `width * 4` 个字节，通道顺序为 RGBA。单次读回上限为 128 MiB。显式引用 `Vec` 类型或调用其方法时，把 `std:collections` 也加入目标依赖并导入 `std.collections`。

Vulkan 默认把图像复制到 CPU 可读的暂存缓冲区，恢复渲染目标布局后可继续绘制。Windows 构建时需要将 `VULKAN_SDK` 指向含 Vulkan-Hpp 和 `Lib/vulkan-1.lib` 的 SDK。使用缺少这些开发文件的 Windows 预编译库时，仍可传入计算着色器路径 `target.read_rgba8("readback.slang")?`，见 [readback.slang](shaders/readback.slang)。仅 Vulkan 使用这个可选参数。

示例的 Vulkan 顶点入口使用 `SV_VulkanVertexID`，直接读取 `VertexIndex`。本例从第 0 个顶点开始绘制，设备未启用 Slang 为 Vulkan 上的 `SV_VertexID` 引入的 `DrawParameters`。其他后端沿用默认入口 `mainVS`。

Windows 钩子用 LLVM 的 `llvm-readobj` 检查 Cacao.dll 的原生导出，只为启用的后端生成 DCI 操作。D3D12 头文件引用 `D3D12MemAlloc.h`，新的 Windows 发布包提供配套头文件；独立安装的 SDK 可设置 `VYX_D3D12MA_INCLUDE`。D3D12 的验证层属于进程级选项，首次创建设备之前应启用，不应在已有非验证设备后重新启用。

Windows 的 OpenGL 4.5 后端用 `Device::open(Backend::OpenGL)?` 打开。新 Windows 发布包已编入 WGL，调用方式与其他四个后端一致。自建源码 SDK 可设置 `VYX_CACAO_OPENGL=ON` 启用上游 GL 和 GLAD。已有 SDK 可指定 `VYX_GLAD_INCLUDE`。设备持有隐藏的 WGL 表面，操作前切换到所属上下文。请在创建线程上使用并释放设备和资源。

五个后端的离屏图像都以左上角为首像素，向右、向下依次排列。像素 `(x, y)` 的红色通道位于 `(y * width + x) * 4`。顶点着色器输出的正 Y 方向朝上。Vulkan 在原生后端转换视口；D3D11/D3D12/WebGPU 使用正高度，OpenGL 使用统一的零到一深度裁剪约定。使用旧版本时自行翻转过图像或顶点 Y 的程序，升级后请去掉对应的补偿。

原生 WebGPU 用 `Device::open(Backend::WebGPU)?` 打开。Windows 发布包同时带有 `dawn.dll`、匹配的 Dawn 头文件和导入库。使用自建 SDK 时，DCI 从 SDK 本身、`VYX_DAWN_SDK` 或 SDK 内 `_deps/dawn-src` 读取匹配的 `include/dawn/webgpu.h` 与 `lib/dawn.lib`；指定外部 Dawn 时必须带相同的运行库进行 SHA-256 比对。像素复制使用 Cacao 的编码器和队列，等待 Dawn 映射完成后再读取。浏览器 WebGPU 由独立的 Web 构建目标提供。

## 构建与依赖

默认从 [Cacao Releases · prebuilt-f1e1a0e2a5d6](https://github.com/NGLSG/Cacao/releases/tag/prebuilt-f1e1a0e2a5d6) 下载与目标匹配的预编译 SDK。版本对应 [master 提交 `f1e1a0e`](https://github.com/NGLSG/Cacao/commit/f1e1a0e2a5d6a21cff458a1b4b0b51815c62849f)。[`releases.cmake`](build/releases.cmake) 固定提交、归档和 SHA-256。`pre-build` 在项目的目标构建目录缓存归档与解压内容，重用前核对归档摘要。升级时同步更新校验值和原生声明。

| 目标 | 发布文件 | 编译和部署 |
| --- | --- | --- |
| Windows x64 MSVC | `Cacao-windows-x64.zip` | D3D11、D3D12、Vulkan、OpenGL 4.5、WebGPU。发布包包含匹配的 D3D12MA/GLAD/Dawn 开发文件与 DXC 运行库。 |
| Linux x86-64 GNU | `Cacao-linux-x64.tar.gz` | 使用 Xlib 和 Vulkan 开发头文件，钩子补齐 GLAD 头文件。与程序一起分发 `libCacao.so` 和 Slang 的全部 `.so*`。 |
| Android arm64-v8a，API 29 起 | `Cacao-android-arm64.tar.gz` | Vulkan、OpenGL ES。使用 NDK 和 Vulkan-Hpp，打包 `out/` 下的动态库。 |

上表中的发布归档和 Linux 所需的附加头文件均校验 SHA-256。Windows 使用发布包内的 Dawn 和 DXC；指定外部 Dawn 时会比对运行库。可用 `VYX_DAWN_SDK`、`VYX_DXC_BIN` 指定本地依赖。其他目标没有匹配的发布包时，构建会报告目标三元组。

已有本地 SDK 或需要自选后端时，在运行 `vyxc build` 或 `vyxc run` 前设置下列变量。

1. `VYX_CACAO_SDK` 指定已有的 Cacao 构建目录或安装前缀。Windows 需要 `Cacao.lib` 和 `Cacao.dll`，Linux 需要 `libCacao.so`，Android 使用 `lib/arm64-v8a/`。请使用与二进制版本和 C++ ABI 匹配的头文件。`VYX_CACAO_INCLUDE` 指向含 `Cacao.hpp` 的目录，默认查找 SDK 的 `include` 和 `../include`。`VYX_SLANG_SDK` 指向含 `include/slang.h` 的 SDK，默认查找 Cacao SDK 及其 `_deps/slang-src`。请同时提供 Slang 动态库和后端依赖。D3D12 还需配套的 `dxcompiler.dll` 和 `dxil.dll`。
2. `VYX_CACAO_SOURCE` 仅在未指定 `VYX_CACAO_SDK` 时启用 Windows 或 Linux 源码构建。指定含 `include/Cacao.hpp` 和 `src/Instance.cpp` 的源码根目录。可用 `VYX_SLANG_SDK` 指定解压后的 Slang SDK 根目录，省略时下载 [Slang v2026.5.2](https://github.com/shader-slang/slang/releases/tag/v2026.5.2)。

源码构建排除 `src/CacaoC.cpp`。Windows 默认编入 D3D11，检测到 Vulkan SDK 和 Vulkan-Hpp 后也编入 Vulkan。用 `VYX_CACAO_VULKAN=ON` 要求启用 Vulkan，或用 `OFF` 关闭。设置 `VYX_CACAO_D3D12=ON` 可从源码编入 D3D12。`VYX_DXC_BIN` 可指定包含 `dxcompiler.dll`、`dxil.dll` 的目录。Linux 使用 Vulkan，需要 Vulkan 开发库、Vulkan-Hpp 和相应窗口系统的开发头文件。

### Android 交叉编译

把项目的 `[systems.android].parallel_runtime` 指向含 ARM64 版 `libvyx_parallel.so`  的安装前缀。在宿主开发者终端设置 `VYX_HOST_CLANG` 为宿主 Clang 的路径，`VYX_CLANG` 为 NDK 的 `toolchains/llvm/prebuilt/<宿主>/bin/clang`，Windows 上使用 `clang.exe`。运行 `vyxc build --triplet aarch64-linux-android29`。构建脚本在宿主执行，DCI 契约和 C++ 位码由 NDK 按目标生成。

### D3D12 扩展

默认 SDK 已提供稀疏纹理和着色率图像接口。着色率图像要求二级可变着色率，图块大小由硬件决定。以 `GetTileSize()?` 的返回值计算坐标，用 `SetRate` 和 `Upload` 准备数据，再通过 `cmd.SetShadingRateImage(&rate)?` 录制上传和绑定。此时纹理的状态为 `ResourceState::ShadingRateSource`。下次上传前须等待上次使用暂存缓冲区的命令完成。

### DCI 工具链

构建需要 CMake、Ninja、Clang C++20 和 [DCI 生产端环境](../../tools/dci/README.zh-CN.md)。可用 `VYX_DCI_TOOL` 指定 `dci.py`，用 `VYX_PYTHON` 指定装有 `jsonschema` 的 Python 3.10+，3.10 还需 `tomli`。

[构建脚本](build/dci/CMakeLists.txt) 读取 [设备](build/device.toml)、[缓冲区](build/buffer.toml)、[渲染](build/render.toml)、[公共 API](build/api/api.toml) 和启用的后端清单。C++ Adapter 用 `--member-api` 对原始头文件中的成员表达式执行重载解析，输出 `cacao.dcib` 和 `dci-cacao.bc`。[native/bindings.vyx](native/bindings.vyx) 保存所有后端的 `extern "dci"` 完整签名。钩子将它原样复制到构建目录的 `std.cacao/` 下，供相对路径 `cacao.dcib` 定位该 SDK 的契约。Vyxc 在编译期校验签名和生命周期，把成员操作展开到调用点。链接时直接引用 Cacao 和后端库。运行时无需 Python、契约或位码。

原生声明按后端用 `@[dci_feature("opengl")] { ... }` 等分组。契约显式关闭某组时，该组不会进入已发布的接口。升级 SDK 时先检查 Vyxc 的不匹配诊断，再按需调整清单、固化声明和调用方，普通构建不会运行 Converter 更新源码。
Windows 钩子将运行时 DLL 放在项目输出目录。Linux 在构建目录的 `std.cacao` 下部署共享库，分发程序时请保留匹配的动态库和着色器，并设置合适的动态库搜索路径。修改原生 SDK、编译器或平台后，建议使用新的 `--build-dir`。

## 离屏资源的生命周期

- `adapters(backend)?` 返回拥有独立名称和硬件信息的列表。`Device::open(backend, index)?` 默认选择 `Backend::Auto` 和第 0 个设备。用 `backend()`、`info()?` 查询实际后端、厂商、显存等信息。`limits()?` 返回纹理尺寸、颜色附件数、缓冲区大小和采样数限制。`graphics_queue_family()` 和 `queue_family_indices()?` 取得图形队列族及所有已创建队列族的索引。
- `gpu.buffer(size)?` 创建清零的 GPU 缓冲区，`gpu.buffer_from(&bytes)?` 上传已有数据。缓冲区长度必须大于零。通过 `write(offset, &bytes)?`、`read()?`、`read(offset, count)?` 和 `dst.copy_from(&src, from, to, count)?` 进行字节传输。超出范围或跨设备复制返回错误。
- WebGPU 的物理缓冲区向上对齐到 4 字节，`size()` 和读写边界仍以用户指定的长度为准。局部写入只需取回首尾未覆盖的字。偏移和长度都按 4 字节对齐时直接在 GPU 上复制，否则经过 CPU 暂存。OpenGL 直接读取当前上下文中的原生缓冲区。
- `gpu.render_target(width, height)?` 创建单采样 RGBA8 纹理。`clear(color)?` 清屏，`draw(&pipeline, vertices, clear_color, instances)?` 先清屏再绘制三角形列表。实例数默认为 1。`graphics_pipeline(path, vertex, fragment)?` 使用 Slang，默认入口为 `mainVS` 和 `mainPS`。
- 在 Vulkan 或 D3D12 上，用 `var cache = gpu.pipeline_cache()?;` 创建缓存，调用 `gpu.graphics_pipeline_cached(&mut cache, "triangle.slang")?`。通过 `cache.get_data()?` 导出字节，使用 `gpu.pipeline_cache_from(bytes)?` 在兼容的设备和驱动上恢复。仅 Vulkan 支持 `cache.merge(&other)?`，两个缓存必须来自同一设备。
- `Buffer`、`RenderTarget`、`GraphicsPipeline` 和 `PipelineCache` 借用所属 `Device`。编译器拒绝资源逃逸和借用期间移动设备。上述快捷传输、绘制和读回方法会等待队列完成，资源离开作用域自动释放。

## 实测范围

| 后端 | 缓冲区 | 离屏清屏 | 绘制 | 像素读回 |
| --- | --- | --- | --- | --- |
| Vulkan | 支持 | 支持 | 支持 | 原生图像复制，可选计算着色器 |
| D3D12 | 支持 | 支持 | 支持 | 原生复制到读回堆，按设备行距解包 |
| D3D11 | 支持 | 支持 | 支持 | 原生暂存纹理，按映射行距解包 |
| OpenGL 4.5 | 支持 | 支持 | 支持 | 直接读取 Cacao 纹理 |
| WebGPU（Dawn） | 支持 | 支持 | 支持 | 等待异步映射，去掉行填充 |

[接口检查](../../tests/cacao/check_api.cmake) 用 Clang 解析当前 SDK 的公开头文件，并核对 `std.cacao.vyi` 中的类型、公开方法名及重载数量、字段名和枚举数值。对 Windows 和 Linux 发布包，包括嵌套的 `QuickPipeline`、`ClearValue` 联合体成员和可导出的暂存池工厂，共核对 334 个公开方法声明、409 个字段和 426 个枚举常量。Android 的窗口只有一个字段，共核对 334 个方法、408 个字段和 426 个枚举常量。签名和析构契约另由 Vyxc 编译时校验。

在具备无绑定资源、稀疏纹理、二级可变着色率和时间戳查询的 D3D12 设备上，设置 `VYX_CACAO_TESTS=12` 和 `VYX_CACAO_EXTENDED_TESTS=12` 可运行[扩展测试](../../tests/stdlib_cacao_advanced.vyx)。在 RTX 5080 上实测了无绑定采样器管理、稀疏纹理映射、两轮着色率图像上传和 GPU 计时。默认 Windows 发布包可直接运行这组测试。

表中的像素读回和提交前释放输入对象由 `std.cacao.offscreen` 测试。直接调用 `std.cacao` 的程序也在五个后端编译 Slang、绘制、提交队列，并检查多阶段反射、回调的执行和释放。Windows 的五个后端额外验证窗口交换链、FIFO 与无垂直同步模式选择及多帧重用。`EasyContext` 在 `vsync=false` 时依支持情况优先 Immediate（D3D12 支持时允许 tearing）、再 Mailbox、最后 FIFO；`GetPresentMode()` 可读取实际模式。见[共同实例化管线](../../tests/cacao/portable_instanced.slang)，显式顶点和实例输入不需要后端专用着色器入口。Vulkan 还提交同时包含两张颜色附件和一张 D32F 深度附件的渲染通道。Linux 的 XCB、Xlib、Wayland 组合验证了 Vulkan 离屏运行，未覆盖桌面窗口呈现。光线追踪、稀疏驻留、可变着色率等接口需要对应的 SDK 和硬件，测试不代表每台设备都支持这些功能。

运行 `build.cacao` 前设置 `VYX_CACAO_TESTS=vk`，或在 Windows 上从 `vk,12,11,gl,wgpu` 中选择 SDK 支持的后端。测试会核对三角形的方向和逐像素颜色、清屏后每个像素的四个通道、非对齐行宽、再次绘制以及设备切换。Vulkan 还会交替使用原生复制和计算着色器，对比同一帧的每个字节。未选择后端时该测试会跳过。另可运行 `language.dci_members` 在无 GPU 环境下验证共享对象、虚方法和异常路径。

设置 `ANDROID_NDK_HOME` 和 `VYX_ANDROID_PARALLEL_RUNTIME` 后运行 `build.cacao_android`。[交叉编译测试](../../tests/cacao/android.cmake) 构建导出 `cacao_probe` 的 ARM64 共享库，核对原生窗口、GLES 声明、C++ 符号及动态库依赖。测试不要求连接 Android 设备，未覆盖设备绘制。
