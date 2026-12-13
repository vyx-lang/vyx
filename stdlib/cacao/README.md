# std:cacao

`std.cacao` 通过 DCI 调用 [Cacao 的 C++ 接口](https://github.com/NGLSG/Cacao/blob/dabd04b59dfc95998dbaa0f7db52d5fbd8dd87ed/include/Cacao.hpp)，保留实例、适配器、设备、队列、资源、描述符、管线和命令编码器的对象关系。可能失败的操作使用 `Result<T,CacaoError>`，错误包含 `code: i32` 和 `message: String`。迁移后已移除仅对应 CacaoC 的 `abi_version()`。

## 运行完整示例

在仓库根目录执行以下命令。需要先按下文配置构建工具和图形后端。

```sh
cd examples/cacao-triangle
vyxc run
```

[示例程序](../../examples/cacao-triangle/main.vyx) 自动选择后端，在一张 800 × 600 的离屏纹理上绘制三角形。运行后打开示例目录下的 `triangle.png` 查看结果。程序不会创建可见窗口。修改 [triangle.slang](../../examples/cacao-triangle/triangle.slang) 中的 `positions` 和 `colors` 可以调整三个顶点的位置和颜色。

## 按 Cacao 的调用顺序编程

在项目中加入 `std:cacao`、`std:collections`，再导入 `use std.cacao;` 和 `use std.collections;`。完整示例的 [Vyx.toml](../../examples/cacao-triangle/Vyx.toml) 还使用了保存 PNG 所需的包。下面是它的渲染部分。

```vyx
const WIDTH: u32 = 800;
const HEIGHT: u32 = 600;

fn render() -> Result<Vec<u8>,CacaoError> {
    let instance = Instance::Create(&InstanceCreateInfo::new(Backend::Auto, "Triangle"))?;
    let adapters = instance.EnumerateAdapters()?;
    if (adapters.is_empty()) { return Err(CacaoError { code: -1, message: String::from("No GPU adapter") }); }
    let adapter = adapters.at(0);
    let info = adapter.GetProperties()?;
    print("GPU: ${info.name}\n");
    let gpu = adapter.CreateDevice(&DeviceCreateInfo::new())?;
    var queue = gpu.GetQueue(QueueType::Graphics, 0)?;

    let compiler = instance.CreateShaderCompiler()?;
    let entry = if (instance.GetType() == Backend::Vulkan) { "mainVulkanVS" } else { "mainVS" };
    let vs = compiler.CompileOrLoad(&gpu, &ShaderCreateInfo::new("triangle.slang", entry, ShaderStage::Vertex))?;
    let ps = compiler.CompileOrLoad(&gpu, &ShaderCreateInfo::new("triangle.slang", "mainPS", ShaderStage::Fragment))?;
    let layout = gpu.CreatePipelineLayout(&PipelineLayoutCreateInfo::new(&gpu))?;
    var desc = GraphicsPipelineCreateInfo::new(&layout, &vs, &ps);
    desc.topology = PrimitiveTopology::TriangleList;
    desc.cull_mode = CullMode::None;
    let pipeline = gpu.CreateGraphicsPipeline(&desc)?;

    var target = gpu.CreateTexture(&TextureCreateInfo::color(WIDTH, HEIGHT))?;
    var cmd = gpu.CreateCommandBufferEncoder()?;
    cmd.Begin()?;
    cmd.TransitionImage(&target, ImageTransition::UndefinedToColorAttachment)?;
    let pass = RenderingInfo::new(&target, [0.035, 0.05, 0.11, 1.0]);
    cmd.BeginRendering(&pass)?;
    cmd.SetViewport(&Viewport::for_target(instance.GetType(), WIDTH, HEIGHT))?;
    cmd.SetScissor(&pass.render_area)?;
    cmd.BindGraphicsPipeline(&pipeline)?;
    cmd.Draw(3, 1, 0, 0)?;
    cmd.EndRendering()?;
    cmd.End()?;
    queue.Submit(cmd)?;
    queue.WaitIdle()?;
    return target.read_rgba8();
}
```

### 接口索引

| 操作 | Vyx 接口与签名 |
| --- | --- |
| 枚举适配器、查询能力、请求队列 | [Instance、Adapter、Device](device.vyx) |
| 选择格式、着色器阶段、用途和状态转换 | [枚举和标志](types.vyx) |
| 创建缓冲区、映射和上传 | [BufferCreateInfo、Buffer、MappedBuffer](buffer.vyx) |
| 创建二维纹理、读写管线缓存 | [TextureCreateInfo、Texture、PipelineCache](render.vyx) |
| 编译 Slang、设置顶点输入、拓扑、剔除和颜色格式 | [ShaderCompiler、PipelineLayout、GraphicsPipeline](pipeline.vyx) |
| 分配和写入描述符集 | [DescriptorSetLayout、DescriptorPool、DescriptorSet、TextureView](descriptors.vyx) |
| 录制、提交和等待 | [CommandBufferEncoder、Queue](encoder.vyx) |
| 设置颜色附件、加载和存储、视口及裁剪 | [RenderingInfo、Viewport、Rect2D](drawing.vyx) |
| 复制缓冲区、绑定顶点和索引、按索引绘制 | [CopyBuffer、BindVertexBuffer、BindIndexBuffer、DrawIndexed](buffer_commands.vyx) |
| 绑定描述符集、调度计算 | [ComputePipeline、BindDescriptorSets、BindComputeDescriptorSets、Dispatch](compute.vyx) |
| 指定同步阶段和资源状态 | [PipelineBarrier、MemoryBarrier、TextureBarrier](barriers.vyx) |

`InstanceCreateInfo` 持有应用名称和特性列表，`DeviceCreateInfo` 持有队列请求和设备特性列表。默认请求一个图形队列。适配器可在创建设备前调用 `QueryLimits()`、`IsFeatureSupported(feature)` 和 `FindQueueFamilyIndex(kind)`。可用 `BackendType`、`AdapterType`、`AdapterProperties` 引用对应的 `Backend`、`AdapterKind`、`AdapterInfo`。配置用 Vyx 记录、枚举和 `Vec`，字符串使用 `String` 或 `&str`。原生枚举编码和指针转换留在包内。

### 所有权与同步

- `Begin()` 后可以执行复制、屏障和计算指令。绘制放在 `BeginRendering()` 和 `EndRendering()` 之间。调用 `End()` 后，`queue.Submit(cmd)?` 消费编码器，命令中引用的管线、纹理、缓冲区、描述符集随命令保留。显式提交不在 Vyx 层自动等待。使用同一个 `queue` 调用 `WaitIdle()?` 再读回。队列离开作用域时也会等待尚未回收的命令。Vulkan 后端按 Cacao 的命令池约束向图形队列提交。
- `CreateBuffer(&info)` 按描述符直接分配，读取前请先初始化要用的字节。用途可以组合，例如 `BufferUsageFlags::TransferDst | BufferUsageFlags::IndexBuffer`。CPU 可访问的缓冲区用 `var m = buffer.Map()?;` 独占借用，在映射上调用 `read`、`write`、`Flush` 和 `Unmap`。作用域退出会自动解除仍有效的映射。显式 `CopyBuffer` 由调用者指定同步，WebGPU 的偏移与长度须按 4 字节对齐。参见[传输和映射示例](../../tests/stdlib_cacao_buffer.vyx)。
- `RenderingInfo::new` 默认清屏并保存结果。要保留已绘制的内容，保持颜色附件布局并将 `color_attachment.load_op` 设为 `AttachmentLoadOp::Load`。从 `Undefined` 转换会丢弃原内容。使用 `Viewport::for_target` 可按后端统一图像方向，也可以直接填入 `Viewport` 各字段。参见[索引绘制](../../tests/stdlib_cacao_render.vyx)。
- 描述符集按布局写入全部槽位，调用 `Update()` 后绑定。录制命令引用该集期间不可改写。当前每次绑定一个集，`first` 是它在管线布局中的序号。着色器可见性可以写作 `ShaderStage::Vertex | ShaderStage::Fragment`。计算着色器读回使用显式的图形到计算、计算到主机屏障，见 [graphics_readback.vyx](graphics_readback.vyx)。
- 同一设备、队列和关联资源应在创建线程上操作。每个队列对象跟踪自己的提交。多次 `GetQueue` 取得的对象分别等待和回收各自持有的命令。

## 保留的快捷写法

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
use std.cacao;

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

Windows 钩子用 LLVM 的 `llvm-readobj` 检查 Cacao.dll 的原生导出，只为启用的后端生成 DCI 操作。D3D12 头文件引用 `D3D12MemAlloc.h`，默认从上游 `third_party/D3D12MA` 读取，独立安装的 SDK 可设置 `VYX_D3D12MA_INCLUDE`。

Windows 的 OpenGL 4.5 后端用 `Device::open(Backend::OpenGL)?` 打开。源码构建时设置 `VYX_CACAO_OPENGL=ON` 启用上游 GL 和 GLAD。已有 SDK 可指定 `VYX_GLAD_INCLUDE`。设备持有隐藏的 WGL 表面，操作前切换到所属上下文。请在创建线程上使用并释放设备和资源。

五个后端的离屏图像都以左上角为首像素，向右、向下依次排列。像素 `(x, y)` 的红色通道位于 `(y * width + x) * 4`。顶点着色器输出的正 Y 方向朝上。Vulkan 和 D3D12 在设置视口时统一方向，OpenGL 在创建私有上下文时设置裁剪原点。使用旧版本时自行翻转过图像或顶点 Y 的程序，升级后请去掉对应的补偿。

原生 WebGPU 用 `Device::open(Backend::WebGPU)?` 打开。请指定启用了 WebGPU 的 Windows x64 Cacao SDK，配套提供 `dawn.dll`。DCI 从 `VYX_DAWN_SDK` 或 SDK 内 `_deps/dawn-src` 读取匹配的 `include/dawn/webgpu.h` 与 `lib/dawn.lib`。像素复制使用 Cacao 的编码器和队列，等待 Dawn 映射完成后再读取。浏览器 WebGPU 由独立的 Web 构建目标提供。

## 构建与依赖

`pre-build` 钩子按以下顺序选择原生库。环境变量在运行 `vyxc build` 或 `vyxc run` 前设置。

1. `VYX_CACAO_SDK` 指定已有的 Cacao 构建目录或安装前缀。Windows 需要 `Cacao.lib` 和 `Cacao.dll`，Linux 需要 `libCacao.so`。请使用与二进制版本和 C++ ABI 匹配的头文件。`VYX_CACAO_INCLUDE` 指向含 `Cacao.hpp` 的目录，默认查找 SDK 的 `include` 和 `../include`。`VYX_SLANG_SDK` 指向含 `include/slang.h` 的 SDK，默认查找 Cacao SDK 及其 `_deps/slang-src`。请同时提供 Slang 动态库和后端依赖。D3D12 还需配套的 `dxcompiler.dll` 和 `dxil.dll`。
2. `VYX_CACAO_SOURCE` 指定含 `include/Cacao.hpp` 和 `src/Instance.cpp` 的源码根目录。可用 `VYX_SLANG_SDK` 指定解压后的 Slang SDK 根目录。
3. 没有指定本地库或源码时，从 GitHub 获取 [Cacao 固定提交](https://github.com/NGLSG/Cacao/tree/dabd04b59dfc95998dbaa0f7db52d5fbd8dd87ed)。x86-64 默认下载 [Slang v2026.5.2](https://github.com/shader-slang/slang/releases/tag/v2026.5.2)。两个归档均按 SHA-256 校验，保存在当前项目构建目录。

源码构建排除 `src/CacaoC.cpp`。Windows 默认编入 D3D11，检测到 Vulkan SDK 和 Vulkan-Hpp 后也编入 Vulkan。用 `VYX_CACAO_VULKAN=ON` 要求启用 Vulkan，或用 `OFF` 关闭。使用 D3D12 时请指定已启用 D3D12 的 SDK。Linux 使用 Vulkan，需要 Vulkan 开发库、Vulkan-Hpp 和 XCB 头文件。

固定版本的 Cacao 缺少 Vulkan 描述符池和描述符集布局的原生销毁操作。[源码构建补丁](build/vulkan_descriptors.cmake) 仅对哈希匹配的头文件在构建目录内补上析构。已有的预编译 SDK 不会改写。若 SDK 也缺少这两项析构，显式传入计算着色器的读回会遗留描述符资源，请使用默认的原生复制或重新从源码构建。默认读回不创建这些描述符。

两种构建方式都需要 CMake、Ninja、Clang C++20 和 [DCI 生产端环境](../../tools/dci/README.zh-CN.md)。可用 `VYX_DCI_TOOL` 指定 `dci.py`，用 `VYX_PYTHON` 指定装有 `jsonschema` 的 Python 3.10+，3.10 还需 `tomli`。

[构建脚本](build/dci/CMakeLists.txt) 读取 [设备](build/device.toml)、[缓冲区](build/buffer.toml)、[渲染](build/render.toml) 和启用的后端清单。C++ Adapter 用 `--member-api` 对原始头文件中的成员表达式执行重载解析，输出 `cacao.dcib` 和 `dci-cacao.bc`。[native/bindings.vyx](native/bindings.vyx) 保存所有后端的 `extern "dci"` 完整签名。钩子将它原样复制到构建目录的 `std.cacao/` 下，供相对路径 `cacao.dcib` 定位该 SDK 的契约。Vyxc 在编译期校验签名和生命周期，把成员操作展开到调用点。链接时直接引用 Cacao 和后端库。运行时无需 Python、契约或位码。

原生声明按后端用 `@[dci_feature("opengl")] { ... }` 等分组。契约显式关闭某组时，该组不会进入已发布的接口。升级 SDK 时先检查 Vyxc 的不匹配诊断，再按需调整清单、固化声明和调用方，普通构建不会运行 Converter 更新源码。

例如 [设备实现](device.vyx) 通过 `check(adapter.QueryLimits())?` 取得 `NativeLimits`，通过 `check(limits.maxBufferSize())?` 读取字段。共享指针、容器和描述符分别有独立类型，移动所有者只转移一次析构责任。Vyx 自动释放作用域中仍持有的对象。原生异常映射为错误码 `-3`，空共享指针映射为 `-4`。清单定义当前选用的 API 范围，部分枚举常量、字段赋值、`span` 构造及后端类型转换仍在清单中指定。

以下节选自 `native/bindings.vyx` 的 `Instance` 声明。所引用的描述符、列表和着色器编译器也在同一个块中声明。私有字段 `_native` 是编译器管理的存储槽，业务代码不能构造或读写它。

```vyx
@[dcib_import("cacao.dcib")]
extern "dci" {
    // std::shared_ptr<Cacao::Instance>
    public Instance {
        _native: *u8,
        pub fn Create(info: &InstanceCreateInfo) -> Result<Instance,i32>;
        pub fn GetType(&self) -> Result<u32,i32>;
        pub fn EnumerateAdapters(&self) -> Result<AdapterList,i32>;
        pub fn CreateShaderCompiler(&self) -> Result<ShaderCompiler,i32>;
        fn drop(&mut self) -> void;
        pub fn clone(&self) -> Result<Instance,i32>;
    }
    // 其余原生类型的声明略
}
```

Windows 钩子将运行时 DLL 放在项目输出目录。Linux 在构建目录的 `std.cacao` 下部署共享库，分发程序时请保留匹配的动态库和着色器，并设置合适的动态库搜索路径。修改原生 SDK、编译器或平台后，建议使用新的 `--build-dir`。

## 接口和生命周期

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

表中的绘制覆盖 `Draw` 和 `DrawIndexed`，包括提交前释放输入对象的情况。显式计算、描述符集和 CPU 映射的实测后端为 Vulkan。当前绘制接口使用单个二维颜色附件和单采样，深度测试关闭。D3D11 的无绑定布局对应 Cacao 的空 `PipelineLayout`。尚未接入窗口呈现、交换链、多颜色附件、光线追踪以及浏览器 WebGPU。

运行 `build.cacao` 前设置 `VYX_CACAO_TESTS=vk`，或在 Windows 上从 `vk,12,11,gl,wgpu` 中选择 SDK 支持的后端。测试会核对三角形的方向和逐像素颜色、清屏后每个像素的四个通道、非对齐行宽、再次绘制以及设备切换。Vulkan 还会交替使用原生复制和计算着色器，对比同一帧的每个字节。未选择后端时该测试会跳过。另可运行 `language.dci_projection` 在无 GPU 环境下验证共享对象、虚方法和异常路径。
