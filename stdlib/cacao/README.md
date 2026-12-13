# std:cacao

`std.cacao` 提供原生图形设备、GPU 缓冲区和离屏绘制。包直接链接 [Cacao 的 C ABI 1](https://github.com/NGLSG/Cacao/blob/dabd04b59dfc95998dbaa0f7db52d5fbd8dd87ed/include/CacaoC.h)。原生句柄和描述符是模块私有实现。公开方法使用 `Result<T,CacaoError>`，错误包含 `code: i32` 和 `message: String`。

## 最小项目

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
    let pipeline = gpu.graphics_pipeline("triangle.slang")?;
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

在 `draw` 之后调用 `let pixels = target.read_rgba8("readback.slang")?;` 可读回颜色。将包内的 [readback.slang](shaders/readback.slang) 放在运行目录，或传入它的实际路径。返回 `Vec<u8>`，每行连续存放 `width * 4` 个字节，通道顺序为 RGBA。显式引用 `Vec` 类型或调用其方法时，把 `std:collections` 也加入目标依赖并导入 `std.collections`。

## 构建与依赖

`pre-build` 钩子按以下顺序选择原生库。环境变量在运行 `vyxc build` 或 `vyxc run` 前设置。

1. `VYX_CACAO_SDK` 指定已有的 Cacao 构建目录或安装前缀。Windows 需要 `Cacao.lib` 和 `Cacao.dll`，Linux 需要 `libCacao.so`。可分放在 `lib` 和 `bin`。请同时提供匹配的 Slang 动态库和所选后端依赖。D3D12 还需配套的 `dxcompiler.dll` 和 `dxil.dll`。
2. `VYX_CACAO_SOURCE` 指定含 `include/CacaoC.h` 和 `src/CacaoC.cpp` 的源码根目录。可用 `VYX_SLANG_SDK` 指定解压后的 Slang SDK 根目录。
3. 没有指定本地库或源码时，从 GitHub 获取 [Cacao 固定提交](https://github.com/NGLSG/Cacao/tree/dabd04b59dfc95998dbaa0f7db52d5fbd8dd87ed)。x86-64 默认下载 [Slang v2026.5.2](https://github.com/shader-slang/slang/releases/tag/v2026.5.2)。两个归档均按 SHA-256 校验，保存在当前项目构建目录。

源码构建使用 CMake 和 C++20 编译器，只构建 Cacao 动态库。Windows 默认编入 D3D11，检测到 Vulkan SDK 和 Vulkan-Hpp 后也编入 Vulkan。用 `VYX_CACAO_VULKAN=ON` 要求启用 Vulkan，或用 `OFF` 关闭。使用 D3D12 时请指定已启用 D3D12 的 SDK。Linux 使用 Vulkan，需要 Vulkan 开发库、Vulkan-Hpp 和 XCB 头文件。Linux 构建在生成目录为上游窗口句柄补充一次显式 XCB 指针转换，原始源码保持不变。

Windows 钩子将运行时 DLL 放在项目输出目录。Linux 在构建目录的 `std.cacao` 下部署共享库，分发程序时请保留匹配的动态库和着色器，并设置合适的动态库搜索路径。修改原生 SDK、编译器或平台后，建议使用新的 `--build-dir`。

## 接口和生命周期

- `abi_version()` 返回原生 ABI 版本。`adapters(backend)?` 返回拥有独立名称和硬件信息的列表。`Device::open(backend, index)?` 默认选择 `Backend::Auto` 和第 0 个设备。用 `backend()`、`info()?` 查询实际后端、厂商、显存等信息。
- `gpu.buffer(size)?` 创建清零的 GPU 缓冲区，`gpu.buffer_from(&bytes)?` 上传已有数据。缓冲区长度必须大于零。通过 `write(offset, &bytes)?`、`read()?`、`read(offset, count)?` 和 `dst.copy_from(&src, from, to, count)?` 进行字节传输。超出范围或跨设备复制返回错误。
- `gpu.render_target(width, height)?` 创建单采样 RGBA8 纹理。`clear(color)?` 清屏，`draw(&pipeline, vertices, clear_color, instances)?` 先清屏再绘制三角形列表。实例数默认为 1。`graphics_pipeline(path, vertex, fragment)?` 使用 Slang，默认入口为 `mainVS` 和 `mainPS`，顶点由 `SV_VertexID` 生成。
- `Buffer`、`RenderTarget` 和 `GraphicsPipeline` 借用所属 `Device`。编译器拒绝资源逃逸和借用期间移动设备。每次传输、绘制和读回都会等待队列完成，资源离开作用域自动释放。

## 实测范围

| 后端 | 缓冲区 | 离屏清屏 | 绘制 | 像素读回 |
| --- | --- | --- | --- | --- |
| Vulkan | 支持 | 支持 | 支持 | 计算着色器，单次最大 128 MiB |
| D3D12 | 支持 | 支持 | 支持 | 未开放 |
| D3D11 | 支持 | 支持 | 当前上游拒绝无布局的管线 | 未开放 |

固定版本的 [D3D11 设备](https://github.com/NGLSG/Cacao/blob/dabd04b59dfc95998dbaa0f7db52d5fbd8dd87ed/src/Impls/D3D11/D3D11Device.cpp) 不创建管线布局，而[共用校验](https://github.com/NGLSG/Cacao/blob/dabd04b59dfc95998dbaa0f7db52d5fbd8dd87ed/src/Device.cpp) 要求非空布局。此时 `graphics_pipeline` 返回上游错误。窗口呈现、其他原生后端和浏览器 WebGPU 尚未接入本包。

运行 `build.cacao` 前设置 `VYX_CACAO_TESTS=vk`，或在具备对应后端的 Windows SDK 上设置 `VYX_CACAO_TESTS=vk,12,11`。已有二进制 SDK 可用 `VYX_CACAO_INCLUDE` 指定含 `CacaoC.h` 的目录以启用布局比对。未选择后端时该测试会跳过。
