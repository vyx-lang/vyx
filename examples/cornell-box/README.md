# 康奈尔盒 · Cornell Box

用 Vyx 写的 Win32 窗口与 Cacao 渲染器。Slang 计算着色器逐像素追踪光路，图形管线用一个全屏三角形显示累积结果。场景由一间开口的房间、两只旋转的白盒和天花板上的矩形面光源构成。

![512 像素的康奈尔盒，左墙红色、右墙绿色，顶部的面光源照亮两只白盒](docs/preview.png)

上图由本项目直接渲染，分辨率 512 × 512，每像素 16384 个样本，最多 32 次散射。没有降噪或后期修图。

## 运行

使用 Windows x64、支持 Vulkan 计算与呈现的 GPU、[Vyx SDK](../../README.md#安装-sdk) 和 Vulkan SDK。首次构建还需要 Clang、MSVC、Windows SDK、CMake、Ninja，以及带 `jsonschema` 的 Python 3.10+ 供 DCI 构建工具使用。在 x64 开发者 PowerShell 中进入本目录后运行以下命令。

```powershell
$env:VYX_CACAO_VULKAN = 'ON'
vyxc run --locked -O2
```

[std:cacao](../../stdlib/cacao/README.md) 的构建钩子会获取固定版本的 Cacao 和 Slang，编译原生库并准备契约。也可以使用[预先构建的 SDK](../../stdlib/cacao/README.md#构建与依赖)。[项目的构建钩子](build/deploy.vyx)把着色器放到 EXE 旁边。移动程序时请一同保留输出目录中的 DLL 和两个 `.slang` 文件。

窗口标题显示采样进度。**空格**暂停或继续，**R** 清空累积并用同一种子重新采样，**S** 保存当前画面，**Esc** 退出。达到采样目标后窗口保留最后一帧。画面按屏幕可用空间缩放，文件始终使用指定分辨率。

## 渲染到文件

```powershell
vyxc run --locked -O2 -- --render --size 2048 --spp 16384 --depth 32 --batch 8 --output cornell
```

`--render` 使用隐藏的 Win32 窗口，最后一批也会呈现一次，随后写文件并退出。运行机器仍需支持 Win32 表面和 Vulkan 交换链。默认输出到程序工作目录，同名前缀会覆盖已有文件。

| 文件 | 内容 |
| --- | --- |
| `cornell.png` | 和预览共用显示颜色。线性均值经过扩展 Reinhard 色调映射和 sRGB 编码，保存为 RGBA8 |
| `cornell.pfm` | 场景线性 RGB，每个通道一个小端 32 位浮点数，行从下往上存储。面光源亮度可以大于 1 |

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `--size` | 1024 | 正方形图像边长，64 到 2048 像素 |
| `--spp` | 4096 | 每像素样本总数，1 到 1048576 |
| `--depth` | 16 | 最大散射次数，1 到 64。设为 1 可观察只有直接光的场景 |
| `--batch` | 4 | 一次调度为每个像素新增的样本数，1 到 32。小批次有利于交互响应 |
| `--seed` | 17 | 随机种子。固定种子可以对比不同批大小 |
| `--output` | `cornell` | 文件路径前缀，省略扩展名。目标目录需已存在 |

## 光路和精度

- [trace.slang](trace.slang) 解析求交房间平面与旋转盒。相机抖动和首次面光源采样使用四维扰乱 Sobol 序列。后续方向按余弦加权采样，第四次散射起用俄罗斯轮盘决定是否继续。
- 每次散射显式采样面光源，同时允许漫反射射线命中光源。两种路径按立体角概率密度做多重重要性采样。深度上限处只保留直接光估计。
- 单条路径使用 FP32。每个颜色通道的辐亮度总和采用无符号 Q32.32 定点数，用两个 `uint` 显式处理进位。每个样本按最近值量化，累加顺序不影响定点和。无效或超出范围的样本会标记该像素，导出时报告错误。
- [renderer.vyx](renderer.vyx) 每像素分配 32 字节，2048² 时显存中的累积缓冲区占 128 MiB。[display.slang](display.slang) 只读显示颜色。[capture.vyx](capture.vyx) 在保存时才复制到主机，用 FP64 计算平均值，再写入 PFM。
- [window.vyx](window.vyx) 用 `std.win32` 管理系统路径和 UTF-16 文本，通过 `extern "system"` 调用 User32。关闭时先退出消息循环，等 Cacao 资源释放后再销毁窗口。

## 验收

在已配置好的[编译器构建目录](../../docs/build.md)上，从仓库根目录运行以下命令。

```powershell
$env:VYX_CACAO_TESTS = 'vk'
ctest --test-dir build -R '^build[.]cornell_box$' --output-on-failure
```

[回归测试](../../tests/cornell_box.py) 会检查光源辐亮度、红绿墙方向、间接照明、采样误差，以及每批 1 个和 13 个样本时的文件一致性。测试还会对自己的 Win32 窗口发送暂停、重启、保存和退出按键。未指定 `vk` 时 CTest 跳过此项。

如果 `VULKAN_SDK` 指向的 SDK 包含 `VK_LAYER_LUNARG_screenshot`，测试会抓取 256 × 256 的交换链图像。从 PFM 独立计算显示颜色后，逐像素检查方向和颜色，每个 8 位通道允许相差 1。
