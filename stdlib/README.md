# Vyx 标准库

[首页](../README.md) · [完整项目示例](../docs/projects.md#第一个带依赖的项目) · [语言设计](../设计文档.md)

## 导入一个包

在 `Vyx.toml` 的 `[dependencies]` 中写 `containers = "std:collections"`，在使用它的目标中加入 `deps = ["containers"]`。源码写 `use std.collections;`。表格第一列链接到使用说明，第二列给出源码模块名，清单中列有目标、传递依赖和原生库。跨包使用类型时，把程序直接导入的包都列入目标依赖。

尤其注意 `std:stb_image` 导入为 `std.image`。`std:std` 则包含四个独立模块。`std:tasks` 管理异步任务，`std:sync` 提供同步原语与作业图。

## 字符串与切片

[`String`](prelude/String.vyx) 随编译器自动导入，无需在项目中声明 `prelude` 依赖。它用 [`Vec<u8>`](collections/vec.vyx) 拥有 UTF-8 字节。`&str` 保存数据地址和字节长度。`&String` 借用整个拥有者，传给接收 `&str` 的函数时可以取得文本视图。

- `s.len()` 计算字节数，`s.char_count()` 计算 Unicode 标量数。`s[i]` 按标量下标读取，越界时触发陷阱。`s.get(i)` 返回 `Option<char>`。
- `s[start..end]` 按左闭右开的字节区间切片，`s.get_slice(start, end)` 在越界或落入字符内部时返回 `None`。视图仍在使用时不能让底层存储失效。
- 连续读取字符请用 `for c in &s`，避免反复从头查找第 i 个字符。`s.into_bytes()` 移交向量，`String::from_utf8(bytes)` 校验后接管存储。

参见[字符串容器](../tests/string_container.vyx)、[切片边界](../tests/string_slices.vyx)和[借用规则](../tests/string_borrows.vyx)。


## 基础与工具

| 包与用法 | 模块 | 能力和外部依赖 | 清单 | 示例 |
| --- | --- | --- | --- | --- |
| [`std:core`](core/README.md) | `std.core` | Box、Rc、Weak、时间、随机数、UUID、URL | [配置](core/Vyx.toml) | [代码](../tests/stdlib_core_values.vyx) |
| [`std:any`](any/README.md) | `std.any` | 安全拥有型类型擦除、原始类型互转与精确类型检查 | [配置](any/Vyx.toml) | [代码](../tests/stdlib_any.vyx) |
| [`std:time`](time/README.md) | `std.time` | 原生高精度单调时钟、区间计时；编译器与标准库共用 | [配置](time/Vyx.toml) | [代码](time/README.md) |
| [`std:std`](std/README.md) | `std.alloc`、`std.bits`、`std.semver`、`std.reflect` | 分配器、整数位运算、版本约束、反射 | [配置](std/Vyx.toml) | [代码](../tests/stdlib_reflect.vyx) |
| [`std:args`](args/README.md) | `std.args` | 进程参数、类型化命令行、帮助、补全、man 页 | [配置](args/Vyx.toml) | [代码](../tests/stdlib_cli.vyx) |
| [`std:io`](io/README.md) | `std.io` | 文件、目录、路径、环境、进程、异步文件 | [配置](io/Vyx.toml) | [代码](../tests/stdlib_io.vyx) |
| [`std:format`](format/README.md) | `std.format` | 终端样式、ANSI 颜色、Unicode 显示宽度 | [配置](format/Vyx.toml) | [代码](../tests/stdlib_format.vyx) |
| [`std:testing`](testing/README.md) | `std.testing` | 测试套件、Mock、基准、JSON 和 JUnit 报告 | [配置](testing/Vyx.toml) | [代码](../tests/stdlib_testing.vyx) |
| [`std:win32`](win32/README.md) | `std.win32` | Windows DLL、符号借用、UTF-16、事件与系统错误 | [配置](win32/Vyx.toml) | [代码](../tests/stdlib_win32.vyx) |

## 容器、算法与并发

| 包与用法 | 模块 | 能力和外部依赖 | 清单 | 示例 |
| --- | --- | --- | --- | --- |
| [`std:collections`](collections/README.md) | `std.collections` | Vec、Stack、Queue、Deque、Dict、Set、有序容器、堆、位集与切片 | [配置](collections/Vyx.toml) | [代码](../tests/stdlib_borrow_iter.vyx) |
| [`std:algorithm`](algorithm/README.md) | `std.algorithm` | 排序、区间查找、筛选、归约 | [配置](algorithm/Vyx.toml) | [代码](../tests/stdlib_algorithm.vyx) |
| [`std:delegate`](delegate/README.md) | `std.delegate` | 单播委托与按订阅顺序执行的多播事件 | [配置](delegate/Vyx.toml) | [代码](../tests/stdlib_delegate.vyx) |
| [`std:tasks`](tasks/README.md) | `std.tasks` | 协作式任务、定时器与 原生并行任务 | [配置](tasks/Vyx.toml) | [代码](../tests/stdlib_parallel_tasks.vyx) |
| [`std:sync`](sync/README.md) | `std.sync` | 线程、作业图、同步及异步原语、通道、Arc 与 WeakArc | [配置](sync/Vyx.toml) | [代码](../tests/stdlib_sync.vyx) |
| [`std:wasm_runtime`](wasm_runtime/README.md) | `std.wasm_runtime` | 内部：单线程裸 WebAssembly 分配器和运行时共同支持 | [配置](wasm_runtime/Vyx.toml) | [代码](wasm_runtime/heap.c) |

## 数据、网络与数据库

| 包与用法 | 模块 | 能力和外部依赖 | 清单 | 示例 |
| --- | --- | --- | --- | --- |
| [`std:serde`](serde/README.md) | `std.serde` | JSON、TOML、YAML、INI、CSV，JSON 和 TOML 支持类型派生 | [配置](serde/Vyx.toml) | [代码](../tests/stdlib_serde_derive.vyx) |
| [`std:regex`](regex/README.md) | `std.regex` | 随包构建 PCRE2，UTF-8 搜索和命名捕获 | [配置](regex/Vyx.toml) | [代码](../tests/stdlib_regex.vyx) |
| [`std:miniz`](miniz/README.md) | `std.miniz` | 随包构建 miniz，zlib、DEFLATE、内存 ZIP | [配置](miniz/Vyx.toml) | [代码](../tests/stdlib_miniz.vyx) |
| [`std:security`](security/README.md) | `std.security` | OpenSSL 3 的 libcrypto，摘要、签名、随机字节和认证加密 | [配置](security/Vyx.toml) | [代码](../tests/stdlib_security.vyx) |
| [`std:sqlite`](sqlite/README.md) | `std.sqlite` | 预编译语句与事务。Windows 用 winsqlite3，其他已配置目标用 sqlite3 | [配置](sqlite/Vyx.toml) | [代码](../tests/stdlib_sqlite.vyx) |
| [`std:orm`](orm/README.md) | `std.orm` | 基于 SQLite 和 serde 的单主键表映射 | [配置](orm/Vyx.toml) | [代码](../tests/stdlib_orm.vyx) |
| [`std:network`](network/README.md) | `std.network` | Windows / Linux 的 TCP、UDP、TLS、HTTP 和 WebSocket，依赖 OpenSSL 和 libcurl | [配置](network/Vyx.toml) | [代码](../tests/stdlib_network.vyx) |
| [`std:http2`](http2/README.md) | `std.http2` | 基于 nghttp2 的客户端与服务端，使用 network 的传输层 | [配置](http2/Vyx.toml) | [代码](../tests/stdlib_http2.vyx) |
| [`std:grpc`](grpc/README.md) | `std.grpc` | 基于 HTTP/2 的 gRPC 消息帧与状态，应用负责 Protobuf 编解码 | [配置](grpc/Vyx.toml) | [代码](../tests/stdlib_grpc.vyx) |
| [`std:logger`](logger/README.md) | `std.logger` | Vyx 构建钩子准备 spdlog，DCI 校验随包提供的签名 | [配置](logger/Vyx.toml) | [代码](../tests/stdlib_logger.vyx) |

## 数学、图像与图形

| 包与用法 | 模块 | 能力和外部依赖 | 清单 | 示例 |
| --- | --- | --- | --- | --- |
| [`std:math`](math/README.md) | `std.math` | 标量函数、定形状 Vector、Matrix 和 Tensor | [配置](math/Vyx.toml) | [代码](../tests/stdlib_math.vyx) |
| [`std:gpu`](gpu/README.md) | `std.gpu` | NVPTX 设备端索引、线程布局及编译器原生 GPU 算子 | [配置](gpu/Vyx.toml) | [代码](../tests/gpu_foundation.vyx) |
| [`std:gpu_attention`](gpu_attention/README.md) | `std.gpu_attention` | 分块在线 FP32 attention、1/2/3-stage 异步 K/V 流水 | [配置](gpu_attention/Vyx.toml) | [代码](../tests/gpu_attention.vyx) |
| [`std:cuda`](cuda/README.md) | `std.cuda` | CUDA Driver 宿主 API、设备/显存/模块、Stream、Event、Graph | [配置](cuda/Vyx.toml) | [代码](../tests/cuda/host_api.vyx) |
| [`std:numerics`](numerics/README.md) | `std.numerics` | GSL、LP64 OpenBLAS 与 SLEEF，统计、拟合、线性代数和 SIMD | [配置](numerics/Vyx.toml) | [代码](../tests/stdlib_numerics.vyx) |
| [`std:fft`](fft/README.md) | `std.fft` | FFTW 双精度频域变换 | [配置](fft/Vyx.toml) | [代码](../tests/stdlib_fft.vyx) |
| [`std:ode`](ode/README.md) | `std.ode` | SUNDIALS 6 常微分方程求解 | [配置](ode/Vyx.toml) | [代码](../tests/stdlib_ode.vyx) |
| [`std:stb_image`](stb_image/README.md) | `std.image` | 随包构建 stb，图像解码、缩放和编码 | [配置](stb_image/Vyx.toml) | [代码](../tests/stdlib_stb_image.vyx) |
| [`std:cacao`](cacao/README.md) | `std.cacao`、`std.cacao.offscreen` | 从 Releases 获取 Windows x64、Linux x64、Android arm64 预编译包，经 DCI 直接调用原生图形 API | [配置](cacao/Vyx.toml) | [代码](../tests/stdlib_cacao_api.vyx) |

## 按场景组合

- [笔记服务](../tests/stdlib_service.vyx) 用 HTTP、serde、SQLite 与 ORM 完成一次请求的读写。
- [异步 HTTP/2](../tests/stdlib_http2.vyx) 演示 TLS 协商、并发处理和流管理。
- [Cacao 三角形](../examples/cacao-triangle) 提供带清单的图形项目。
- [康奈尔盒](../examples/cornell-box/README.md) 在 Win32 窗口中用 Cacao 渐进渲染，支持保存 PNG 和线性 HDR 图像。
- [SDK 组合用例](../tests/stdlib_sdk_combined.vyx) 展示多个包在同一个程序中的使用方式。

测试目录中的部分程序以退出码 42 表示通过，部分需要独立原生对象、测试数据或本地服务。运行它们时请使用[对应的 CTest 入口](../docs/build.md#验证当前编译器)。
