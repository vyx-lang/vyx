# Vyx 项目与命令行

[首页](../README.md) · [标准库](../stdlib/README.md) · [编译器构建](build.md) · [命令定义](../compiler/driver/cli/schema.vyx)

## 第一个带依赖的项目

运行 `vyxc new totals`，进入 `totals` 目录，用下面两个文件替换模板。项目名、目标名、依赖别名和源码模块名可以各自命名。

**Vyx.toml**

```toml
[project]
name = "totals"
version = "0.1.0"
default = "app"

[dependencies]
containers = "std:collections"

[targets.app]
kind = "exe"
sources = ["src/**/*.vyx"]
deps = ["containers"]
```

**src/main.vyx**

```vyx
module app;
use std.collections;

fn main() -> i32 {
    var values = Vec<i32>::new();
    values.push(19);
    values.push(23);
    var total = 0;
    for value in &values {
        total += *value;
    }
    print("${total}\n");
    return 0;
}
```

```sh
vyxc run --target app
vyxc metadata
vyxc build --target app -O2 -j4 --artifact-file product.txt
vyxc build --target app -O2 -j4 --artifact-file product.txt
```

第一条命令打印 `42`。`metadata` 输出解析后的包图。最后两行使用相同配置，第二次可以复用第一次的构建结果。`product.txt` 记录单个目标/ABI 的产物绝对路径。默认构建目录是项目下的 `.vyx/build`，用 `--build-dir DIR` 可单独指定。也可在父目录执行 `vyxc run --manifest totals/Vyx.toml -- arg1 arg2`。

`build -jN` 先验证全部 ABI 组，再逐组复用同一个并行预算调度就绪模块；内部直接执行编译工具，不为每个作业启动脚本解释器。普通无环 Vyx 模块只执行一次前端得到接口与 LLVM IR，循环依赖仍分组等待完整接口。增量构建保留内容未变化的接口时间戳，私有实现修改无需让使用方重复编译。项目子编译默认各占一个 worker，避免与外层作业并行预算相乘。

### 原生项目构建驱动

安装 SDK 后，`vyxc new/build/check/run/test` 默认由编译器本身解析 TOML、规划目标及模块依赖、调度原生任务、链接并发布产物；不要求安装或启动 CMake、Ninja。默认在标准错误（stderr）显示真实任务进度，例如 `[3/8] Compile src/main.vyx to work/modules/main.ll [12.345 ms]`、`[8/8] Link app to work/out/app [8.210 ms]`。项目源码使用项目相对路径、标准库显示 `stdlib/`、中间产物显示 `work/` 或 `check/` 相对路径，最终主产物保留完整绝对路径。并行任务以实际成功完成的先后报告，缓存命中逐项显示 `Cache 源 to 产物 [耗时 ms]`；Cache 耗时是本次命中校验成本，不是历史编译耗时。每个阶段由 `std.time` 的原生单调时钟测量。每个显式选定目标记录真实依赖闭包中最早的源码规划开始与其产物实际链接/缓存确认完成之间的独立墙钟耗时（含共享依赖的等待和实际调度延迟，不是独占CPU时间，也不是任务时长求和）；相互共享依赖或并行工作的目标时段可重叠。所有目标及钩子、导出和收据成功后，才按用户选择顺序集中输出 `Target app`、`output: /.../app`、`Duration: 12.345 ms` 三行；不同 ABI 的目标标题附上 ABI。最后唯一的 `Total: 123.456 ms` 是原生项目命令入口至所有产物完成的实际墙时（包含项目规划、ABI探测、依赖解析、钩子、导出与收据的工作，不包括run/test实际程序执行），不对各目标重复计时值求和。失败不输出成功目标摘要。原生 C/C++ 缓存候选始终调用真实 Clang 依赖预处理，并比较上一次成功编译的权威 depfile，建立头文件内容快照；搜索路径中新增/删除优先级头文件或 `__has_include` 的结果改变均会使缓存失效，扫描失败强制实际编译诊断。此项实际依赖验证/快照耗时也纳入该源的 Cache 或 Compile 阶段。各 ABI 独立计数及统计。颜色根据 stderr TTY/终端能力自动启用；`--color auto|always|never` 或 `VYX_COLOR` 可显式控制，`NO_COLOR` 抑制构建颜色，普通重定向默认无转义码。`--verbose`（`-v`）保留详细日志，包括 `vyxc: project backend=native; ABI ...`、`vyxc: jobs executed N, reused M` 和每个 ABI 的独立 `ABI tasks:` 统计（真实墙时、执行任务时长之和、Cache校验时长之和）；默认不显示这些细节。`--quiet`（`-q`）隐藏普通进度及最后摘要，但不隐藏错误、build 的机器产物路径或程序输出，两者互斥。`build --build-output auto` 默认真实终端仅显示统一摘要；当 stdout 重定向时仍保持裸绝对产物路径机器协议（摘要在 stderr），也可显式 `--build-output summary` 只显示可读摘要、`--build-output paths` 保持机器路径，或设置环境变量 `VYX_BUILD_OUTPUT` 为对应值。JetBrains/VS Code 可见构建控制台默认选择 summary，避免重复路径，机器接口调用不改变。`run`、`test` 的构建摘要全部在 stderr，stdout 归实际程序；`metadata` 始终输出 JSON；`--artifact-file`、`--artifact-manifest` 内容和格式保持不变。源文件、接口、C/C++ 头文件、工具链和目标 ABI 分别参与增量失效；切换 SDK 自动使用不同的工作身份，不需手工删除旧缓存。

跨 ABI 的可执行文件/动态库通过所选目标 Clang/sysroot 构建实际应用运行库与并行 provider；Wasm、NVPTX、CUDA PTX/CUBIN 和产物 SHA-256 清单均由原生项目驱动编排。构建脚本使用实际宿主可执行文件、独立 argv 和环境，Cargo 依赖使用 SDK 自带的 DCI 适配器。用户自行编写的脚本仍可主动调用外部程序。对于尚未支持的目标系统或源码工具，编译器直接报告错误，不会隐式启动 CMake。CMake 仍用于开发者从源码构建编译器/MLIR 本身；这与安装后的项目驱动不同。旧项目图仅能通过显式 `VYX_PROJECT_ENGINE=legacy` 选择，用于历史 SDK 回归。

`CFLAGS`、`CXXFLAGS`、`LDFLAGS` 可提供相应原生编译/链接参数；引号用于保留空格，不进行 shell 展开。目标三元组、CPU、sysroot 和产物位置应通过对应项目选项设置。

### 编辑器自动添加标准库依赖

使用支持标准 `workspace/applyEdit` 的 LSP 客户端时，接受 `use std.math` 模块补全、完成 `use std.math;`，或选中已导入模块中尚缺依赖的 `Matrix` 等符号补全，均可自动修改对应的 `Vyx.toml`：添加 `std:math`（已有别名则复用）及实际包含此源文件的目标 `deps`。一个文件由多个目标共享时，只更新实际拥有它的目标；仅在 `systems.<platform>` 中声明的源文件，则只修改当前宿主真实拥有该文件的平台分支，避免向其他平台引入额外依赖。已有文件打开时不自动写入清单；诊断 `VYXSDK001` 提供添加依赖的 quick fix。其他软件包同理，名称由安装 SDK 清单及模块声明确定，不会自动联网。

编辑通过客户端标准工作区编辑完成；开放的 `Vyx.toml` 使用实时未保存内容及文档版本，不覆盖不一致的版本。保留已有注释、换行、格式与无关数据；重复操作不产生重复依赖。不支持版本绑定编辑的客户端、无法安全定位的项目/清单或无法确定目标时，保留诊断并拒绝自动编辑。客户端拒绝或取消后不自动重试。VS Code、JetBrains 插件需使用支持 Vyx.toml 同步的新版本。
## 模块和目标

- `[dependencies]` 中的 `containers` 是清单内的别名。目标通过 `deps` 使用它。源码中的 `use std.collections;` 取自库的 `module` 声明。仅写入 `[dependencies]` 不会自动将名称引入源码。
- 每个参加项目扫描的 Vyx 源文件都要写 `module`。同一模块可以拆到多个文件。`sources` 按列出顺序收集文件，每个通配符内部按路径排序。`pub` 公开声明，默认可见性为私有。
- `use app.model as model;` 为模块取别名。导入前缀后可省略该前缀，剩余路径不唯一时要以别名或更长路径区分。详见[模块测试](../tests/check_modules.cmake)。
- `--target` 选择清单目标，可重复传入。`build --triplet` 可重复选择 ABI；`--backend TARGET@TRIPLE` 可显式混合不同后端。`--target-cpu`、`--sysroot` 只覆盖一个 ABI。`run` 用于当前宿主可执行的单个程序。

| `kind` | 产物与配置 |
| --- | --- |
| `exe` | 可执行程序，默认类型 |
| `static`、`shared`、`object` | 静态库、共享库、对象文件。`sources` 可包含 Vyx、C 和 C++ 文件 |
| `prebuilt` | `artifact` 指定已有原生库，`interfaces` 可列出配套的 `.vyi` |
| `wasm` | 独立 Wasm 模块，默认 `wasm32-unknown-unknown`，用 `exports` 指定导出符号 |
| `nvptx` | PTX 及宿主启动头文件，默认 `nvptx64-nvidia-cuda`，用 `kernels` 指定内核符号 |

原生系统差异可写在 `[targets.app.systems.windows]` 等表中，选择额外源码和 `libs`。裸库名交给链接器搜索，`./lib/example.a` 按所属清单目录解析。`[systems.linux]` 可提供系统默认值，`[platforms."aarch64-linux-android24"]` 可覆盖特定三元组的设置。实际配置见 [std.io](../stdlib/io/Vyx.toml)、[std.network](../stdlib/network/Vyx.toml) 和[系统配置测试](../tests/project_systems.py)。

## 在一个宿主构建多个后端

同一项目、同一种目标需要多个 ABI 时，重复 `--triplet`；多个目标与多个 ABI 形成笛卡尔积：

```sh
vyxc build --target app --triplet host --triplet aarch64-linux-android24 -j4 --output-dir dist
```

当项目包含原生程序、Wasm 或 PTX 等不同种类目标时，用 `--backend TARGET@TRIPLE` 指定精确的目标/ABI 对：

```sh
vyxc build --backend app@host --backend app@aarch64-linux-android24 \
  --backend web@wasm32-unknown-unknown --backend gpu@nvptx64-nvidia-cuda \
  --output-dir dist --artifact-manifest artifacts.json -j4
```

`host` 解析为宿主工具链的 ABI；`auto` 使用目标类型的默认 ABI。不能将 `--backend` 与 `--target`、`--triplet` 合用，重复的目标/ABI 对只构建一次，不相容的类型在任何后端开始编译前报错。每个 ABI 使用独立的工作树、依赖图、编译器参数、钩子与链接器，整个命令共享指定的并行任务预算，不会执行跨平台产物。

多 ABI 构建通过项目的 `systems` 和 `platforms` 表选择工具链；通常无需反复修改宿主环境。例如在 Windows 上同时使用宿主 Clang、Android NDK 和 Linux 交叉 sysroot：

```toml
[systems.android]
clang = "C:/Android/ndk/toolchains/llvm/prebuilt/windows-x86_64/bin/clang.exe"
clangxx = "C:/Android/ndk/toolchains/llvm/prebuilt/windows-x86_64/bin/clang++.exe"

[platforms."x86_64-unknown-linux-gnu"]
sysroot = "./toolchains/linux-x64"
toolchain_args = ["--gcc-toolchain=C:/toolchains/linux-x64/usr", "-fuse-ld=lld"]

[platforms."nvptx64-nvidia-cuda"]
cpu = "sm_75"
```

精确 ABI 的设置优先于系统默认值。支持 `clang`、`clangxx`、`archiver`、`nm`、`wasm_ld`、`cpu`、`sysroot`、`runtime`、`parallel_runtime`，以及 `toolchain_args`、`link_args`、`libs`。NVPTX 还支持可选 `ptxas`、`ptxas_args` 输出实际 CUBIN，同时保留 PTX。工具绝对路径和相对清单目录的路径均可指定；裸工具名按 PATH 搜索。`toolchain_args` 会参与目标 C/C++ 的配置检测、编译和链接；不要在其中重写 ABI 或 sysroot。多 ABI 时，把 CPU、sysroot 差异放到各平台表，不使用一个全局覆盖。

跨原生可执行文件/动态库构建时，如果没有指定目标 `runtime`，Windows、Linux、Android 和 macOS 按目标头文件、布局和 ABI 编译应用运行库，不使用宿主 archive。需要 `sdk:parallel` 的跨平台目标可指定预编译 `parallel_runtime`，没有指定且 SDK 中没有该 ABI 的 provider 时，用目标 C++ 工具链构建它。真实的系统库、SDK、启动对象及目标 C++ 标准库必须可用；没有目标 sysroot 时，支持的 CPU 仍可生成不依赖 libc 的对象/静态库，而不是伪造可执行文件。Apple 动态库/可执行文件需要相应的合法 SDK。PTX 生成不要求运行 GPU。

产物导出使用 `--output-dir`，布局为 `dist/<triplet>/<target>/<filename>`。JSON 清单通过 `--artifact-manifest` 指定，未指定时多后端构建默认写入构建目录下的 `artifacts.json`。每条记录包含目标名、请求 ABI、工具链规范化 ABI、系统、产物类型、主产物路径和所有枚举产物的大小与 SHA-256；PTX 头文件（含 CUDA host 公共接口和 TMA TensorMap 编码头）、项目动态库依赖、Windows 导入库和部署的 SDK provider 也随对应目标导出。系统安装库及未声明的第三方动态依赖不自动打包。失败的构建不会写出本次成功清单。单个目标/ABI 的旧 `--artifact-file` 仍记录一个路径。产物、清单与收据路径拒绝用户创建的符号链接及 Windows 重解析点；macOS 仅在系统根别名 `/var`、`/tmp`、`/etc` 的真实目录身份及规范路径分别匹配 `/private/var`、`/private/tmp`、`/private/etc` 时统一为该物理路径，其下的其他链接仍拒绝。

实际回归见 [多后端矩阵](../tests/project_matrix.py)，其 PTX 检查只编译、不运行 GPU。

NVPTX 设备端的原生线程、共享内存、Warp/Tensor Core 算子及宿主 CUDA 资源管理，详见 [GPU 后端指南](gpu.md)。

## 包、构建脚本与缓存

依赖可选 `std:包名`、相对 `path`、`git` 加完整 `rev` 或注册表中的 `package` 加 `version`。用 `target` 指定依赖包中的目标。`--registry` 或 `VYX_REGISTRY` 指定注册表，`vyxc publish` 向该注册表发布当前 Git 提交。参见[注册表测试](../tests/package_registry.py)。

| 操作 | 命令 |
| --- | --- |
| 解析版本并写入 `Vyx.lock` | `vyxc resolve` |
| 重新选择满足约束的版本 | `vyxc resolve --update` |
| 要求锁文件与当前清单一致 | `vyxc build --locked` |
| 读取包和传递依赖 | `vyxc metadata` |

`[build-dependencies]` 提供宿主构建依赖。`[scripts.名称]` 声明脚本的 `sources`、`deps` 和 `args`，`[hooks]` 把脚本分配到各阶段。同一阶段按数组顺序执行，出错时停止。脚本拥有普通宿主程序的权限，构建陌生项目时请先检查脚本和依赖。

交叉编译时，推荐为各 ABI 配置前述工具链设置；单一目标也可用 `VYX_CLANG` 指向目标工具链。若它无法生成宿主可执行文件，可用 `VYX_HOST_CLANG` 指定宿主 Clang。项目用后者确定宿主三元组并编译脚本，运行脚本时 `VYX_BUILD_CLANG` 仍指向目标工具链。参见 [Cacao 的 Android 配置](../stdlib/cacao/README.md#android-交叉编译)。

```text
pre-build → pre-configure → post-configure → pre-compile
          → post-compile → pre-link → post-link → post-build
```

需要参与模块扫描的源码应在 `pre-configure` 或更早生成。`@build/` 指向本次构建目录。[编译器项目](../Vyx.toml) 用这个机制生成版本模块。[日志库](../stdlib/logger/Vyx.toml) 在构建前准备 spdlog 和 DCI 契约。[Cargo 依赖](../DCI.md#vyx-项目导入-cargo-库) 则由项目构建器自动提取契约、生成绑定并链接。

每次构建仍会执行已声明的钩子。输入不变时可跳过扫描和配置，单个模块的实现变化会重编该模块，公开接口变化会使其消费者失效。保留 `.vyx/` 可复用构建和包缓存。详见[缓存实现](../cmake/project/cache.cmake)和[增量基准](../tools/bench/performance/README.md)。

## 单文件和分步产物

下面的命令从仓库根目录运行，使用已安装的 `vyxc`。`tests/native.vyx` 运行后打印 `AB`，并以 42 退出。

```sh
vyxc tests/native.vyx --emit=syntax
vyxc tests/native.vyx --stop-after-parse -o native.ast
vyxc tests/native.vyx --stop-after-sema -o native.mir
vyxc tests/native.vyx --emit=mir --mir-opt=2 -o optimized.mir
vyxc tests/native.vyx --emit=lowered-mlir -o native.mlir
vyxc tests/native.vyx --emit=llvm --llvm-opt=2 -o native.ll
vyxc tests/native.vyx -c -o native.o
```

| 要查看的内容 | `--emit` 的取值 |
| --- | --- |
| 语法、源码区间、类型和控制流 | `syntax`、`ast`、`mir`、`hir`（未优化 MIR 的兼容名） |
| MLIR 和 LLVM 阶段 | `mlir`（默认）、`opt-mlir`、`lowered-mlir`、`llvm`、`bc` |
| 原生产物 | `asm`、`obj`、`exe`、`cpp`（含目标汇编的 C++ 翻译单元） |
| 模块、属性和跨语言事实 | `deps`、`vyi`、`effects`、`dcib`、`dci-requests`、`lsp-index`（语言服务语义索引内部诊断）、`lsp-members`（类型成员与关联方法语义索引内部诊断） |

`-O0` 至 `-O3` 设置整体优化级别。`--mir-opt` 和 `--llvm-opt` 可以分别覆盖。`--module-source` 注册模块源码，`--interface` 加载指定接口，`--interface-root` 指定接口搜索目录。消费接口时仍要链接实现。参见 [Effect 的源码和接口对照](../Effect.md#22-对比源码与接口)和 [DCI 双端示例](../DCI.md#2-用-vyx-导出并调用两个函数)。

## 查询驱动能力

```sh
vyxc --help
vyxc help --json
vyxc help link
vyxc build --check-args -kj4 --target=one --target two
vyxc completion bash
vyxc man opt
```

`--check-args` 只检查参数并输出解析结果。`completion` 支持 `bash`、`zsh`、`fish`、`powershell`。应用可复用同一套 [std.args](../stdlib/args/README.md)。

独立优化与链接使用 `vyxc opt` 和 `vyxc link`。`vyxc jit` 和 `vyxc repl` 需要配套的 LLVM `lli`。Web 工具入口为 `vyxc web`，设备端还提供 `vyxc ptx-link` 和 `vyxc cuda-bundle`。每个子命令都可加 `--help` 查询实际参数。

## 格式化源码：`fmt`

```sh
vyxc fmt src/main.vyx             # 原地格式化一个或多个文件
vyxc fmt src                       # 递归处理目录中的 .vyx / .vyi
vyxc fmt --manifest Vyx.toml       # 只选取清单中的源码，不下载依赖或执行构建脚本
vyxc fmt --target app --check      # CI：需要格式化时退出 1，不修改源码
vyxc fmt --diff src/main.vyx       # 输出统一 diff；存在差异退出 1
vyxc fmt --stdout src/main.vyx     # 只打印一个文件
vyxc fmt - < src/main.vyx         # 从 stdin 读取，输出到 stdout
vyxc fmt --indent 2 src/main.vyx  # 缩进宽度默认为 4 个空格
```

原生格式化器使用编译器的具体语法树、词法记号和 AST。保持字符串、字符、数值拼写、注释以及整个插值字符串原文；区分泛型、生命周期、借用与相邻 `>>` 右移记号。候选输出再次用真正的词法器扫描并逐一验证记号/注释原文，再一次性完成整个输入集合的预检，逐个原子替换发生变化的文件；不改变无变化文件的时间戳，在 POSIX 保留原权限。`--check` 和 `--diff` 均为只读。保留首个换行决定的 LF/CRLF 文件风格；不会自动重排 import、增删逗号或执行语义重写。

不指定文件时，在当前目录及其父目录查找 `Vyx.toml`；默认格式化清单中本项目的目标、脚本及各系统源码，`--target` 可重复以限制目标。支持 `*`、`?`、字符类和 `**` 目录递归模式；生成的 `@build/` 源码、依赖包及清单模式中遇到的符号链接目录/文件不处理。显式文件要求最终路径为普通 `.vyx` / `.vyi` 源码；显式选择的路径仍遵守系统的父目录解析规则，不能把项目筛选和显式路径混用。

## 生成 API 文档：`doc`

```sh
vyxc doc --format markdown -o API.md
vyxc doc --target app --format html -o api.html
vyxc doc src --format json -o symbols.json
vyxc doc src/main.vyx --private   # 包含非 public 声明
```

`doc` 与 `fmt` 共用项目/目录/目标筛选，默认只呈现公开 API。编译器的源 AST 保留模块、声明和签名原始拼写，关联 `///`、`/** */` 文档注释和 `//!` 模块说明；输出包含模块/类型/成员之间的链接，以及按声明标识生成的稳定锚点。HTML 是独立静态页面，安全转义原始 HTML，并渲染文档段落、行内代码和围栏代码示例；JSON 可供 IDE、索引器及其他工具使用。未指定 `-o` 则输出到 stdout。拒绝将文档覆盖到任意输入源码（含同一文件的链接别名），并在生成成功后原子写入。

该命令有意从源码提取文档，不进行完整类型检查、依赖解析或者执行代码示例；需要类型与所有权验证请使用 `check`。

## 快速检查与测试：`check`、`test`

```sh
vyxc check src/main.vyx            # 语法、类型、所有权；不产生代码/可执行文件
vyxc check                         # 检查当前项目所有目标（含各自的依赖）
vyxc check --target app -j4        # 真实项目 DAG 的语义检查
vyxc check --target app --triplet x86_64-unknown-linux-gnu
vyxc test                          # 运行标记为 test=true 的宿主可执行目标
vyxc test --target unit --target integration -j4
vyxc test --fail-fast              # 失败后不执行剩余测试
vyxc test --target unit -- --filter math  # 将 -- 后的参数原样转发给测试程序
```

项目 `check` 重用真实目标与模块依赖、导入接口、属性、目标布局和 C/C++ 工具链。Vyx 模块仅生成供依赖使用的已检查 `.vyi` 界面，不运行 LLVM 代码生成；C/C++ 输入使用 `-fsyntax-only`，不产生对象。检查缓存与正式构建分开。不运行链接和链接后的构建脚本；必要的预构建、预配置及预编译脚本仍会执行，以支持生成源码。项目模式使用清单配置，直接源码模式可以指定 `--interface`、`--attr` 等前端选项。

测试是实际构建并启动宿主可执行目标。新项目可以为多个测试目标分别声明 `test = true`：

```toml
[project]
name = "sample"
default = "app"

[targets.app]
sources = ["src/main.vyx"]

[targets.unit]
sources = ["tests/unit.vyx"]
test = true

[targets.integration]
sources = ["tests/integration.vyx"]
test = true
```

未标记时，可使用常见的 `tests` 或 `test` 目标名，或者显式 `--target NAME` 指定某个宿主可执行目标。测试程序规范为退出 0 表示成功，非零表示失败；每个程序独立启动，进程工作目录为项目根目录，所有参数字节原样传递。驱动输出每个目标的 PASS/FAIL、失败退出码及总计，默认执行全部测试，任何测试失败使驱动退出 1。详细断言、过滤、报告及基准功能见 [std:testing](../stdlib/testing/README.md)。
## 编辑器语言服务：`lsp`

编辑器通过标准 [LSP 3.17](https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/) 的 stdio `Content-Length` JSON-RPC 启动 `vyxc lsp`，不需要专用网络服务。客户端从 `initialize` 返回值读取真实 capabilities；服务支持 UTF-16 位置、完整/增量文档同步、诊断、文档/工作区符号、hover、定义、引用、准备重命名与重命名、补全、签名帮助、语义高亮和全文件格式化。可在客户端配置 `command: "vyxc"`、`args: ["lsp"]`。

- 语言服务直接使用编译器 AST、类型与所有权分析和实际解析后的声明身份，不做文本名称猜测。未保存文件构成内存覆盖；显式 `rootUri`/`workspaceFolders` 所对应的 `Vyx.toml` 中声明的普通源码和接口可建立声明目录（无 256 文件整体截断，不执行构建脚本，不下载依赖，不递归扫描任意目录）；语义分析按实际源码 module/use 依赖闭包检查，不等同全项目编译。
- 局部变量与跨文件命名函数的引用/重命名基于实际解析的声明身份，包括可证明的函数值引用。跨模块重命名只在显式清单内的完整、可检查工作区中提供：以模块反向依赖和候选同名词元验证覆盖、检查绑定冲突，对候选修改重新编译并对照身份；超过安全分析预算或覆盖不完整时显式拒绝。客户端声明 `workspace.workspaceEdit.documentChanges` 时返回每份打开文档的实际版本（未打开文件版本为 `null`）；否则返回标准 WorkspaceEdit.changes。不会修改磁盘源码，不承诺清单范围外的消费者或任意方法/重载批量重命名。
- 补全优先当前语义结果；在局部不完整输入时复用严格匹配的最近成功检查快照或构造可实际重新编译的局部表达式。在已验证记录类型的简单接收者上提供可见字段及匹配共享/可变接收者的 inherent 方法，不能证明时不提供猜测候选。诊断运行真正的编译器检查，未参与当前文件的位置错误会报告为信息诊断；重复同字节版本可重用仍有效的缓存，文件变更通知会刷新。
- 函数/方法和当前文档声明的结构体可提供实际签名、参数/字段 snippet 与 UTF-16 精确替换范围；不提供 snippet 能力的客户端获得普通插入文本。已存在的 `(` 或 `{` 不重复插入。标准 `textDocument/signatureHelp` 在能解析实际调用时使用已选重载身份，在同作用域显示其他重载，局部未完成调用则使用实际声明及当前参数序号。不能证明的限定接收者不返回无关同名候选。
- 模块声明 `use std.i` 等使用工作区清单和安装 SDK 的真实模块头进行前缀补全。标准库候选注明实际依赖所需的 `[dependencies]`、目标 `deps`；支持工作区编辑的客户端可自动添加依赖，使用编辑器当前 manifest 版本进行标准工作区编辑；打开旧文件仅提示并提供 quickfix。合法 Vyx 的模块路径用点分隔；控制台内建 `print("hello");` 不需要虚构的 `std::print` 导入；该真实内建可参与 `pri` 补全和签名帮助。
- `textDocument/semanticTokens/full` 与 `/range` 使用 UTF-16 相对位置及初始化返回的标准 token legend，优先检查后的声明/引用身份，以 AST 与局部词法类别保留尚未完整输入代码中的已有高亮。函数及调用、类型、结构体、成员、参数、局部变量有不同角色与修饰；过期/不完整分析不能取代真实诊断。客户端决定配色主题，未宣告语义 tokens delta 编辑支持。
- `mat.`、`foo().`、`object.field.` 与 `Matrix<f32,3,3>::` 使用专用编译器成员探针解析原始接收者表达式及具体类型，匹配真实 `impl` 的类型/常量参数、可见性和借用可变性。只返回对应实例成员或关联函数，不会退回无关全局符号；矩阵形状、方法自身泛型及签名参数如实显示，`mat.reshape::<1,9>(` 使用实际显式参数绑定。方法模板在能推导时保留推导调用，无参数需显式泛型时提供可编辑片段。普通全局补全和目录索引不启动此专用探针。
- 实例 `value.` 还支持 UFCS（统一函数调用语法）。例如 `fn to_string(m:Matrix<f32,3,3>)->String` 可以用 `mat.to_string()` 调用；补全和签名使用生产编译器的首参匹配、实际类型/常量推导、可见性、借用可变性、重载及方法优先，片段不重复插入接收者。静态 `Type::` 不混入 UFCS。未显式声明约束的泛型函数候选表示其签名可匹配；若函数体使用未声明的额外类型操作，仍由实例化时的编译器验证。
- 主进程使用有界独立工作进程队列，默认 2 个并发工作进程（`VYX_LSP_WORKERS=1..8`），在进行编译器语义查询时继续消费 stdio。`$/cancelRequest` 取消对应排队请求或终止已启动的独立工作进程及其编译子进程，返回 RequestCancelled；内容版本发生变化时过期查询返回 ContentModified，过期诊断不会发布。诊断合并并优先交互请求；打开文档总文本限制为 32 MiB，单次协议消息有明确安全上限但不限制整个目录索引。协议客户端须按 ID 匹配响应并消费异步通知。
- 目录后台 worker 将真实 AST 声明按文件内容指纹构建不可变二进制分片、原子发布清单；跨 worker / 服务器重启共享，更新/删除/重命名只替换相关分片。选定依赖完整时，实际编译器语义索引结果也可按精确 URI 与源码字节键复用（`VYX_LSP_DISABLE_SEMCACHE=1` 可禁用语义缓存）；不完整、外部依赖或验证失败时重新编译。缓存存于受当前用户保护的本地缓存目录，独立于源码。 编译器内部语义索引 `--emit=lsp-index` 使用有版本标记的紧凑路径表与位置元组（schema 2），相同源路径/语义身份/字节范围在传输前去重；该内部诊断格式并非 LSP 对外协议，工作进程仍核查真实源字节及精确身份。
- `workspace/symbol` 对精确或窄查询返回标准数组，匹配数超过 1000 时显式报告响应分页上限，不假装为空。扩展请求 `vyx/workspaceSymbolPage` 接受 `query`、`offset`、`limit`（1–1000），返回 `{symbols,total,offset,limit}`；`vyx/workspaceIndexStats` 返回完整磁盘文件、符号、函数和类型计数以及打开覆盖数；这是声明目录统计，不是全库类型检查。补全按输入前缀筛选，超过 2048 候选时返回标准 `CompletionList` 并标记 `isIncomplete`。
- 支持动态文件监听注册的客户端会收到 `client/registerCapability`；文件变更、删除、改名、保存通知触发索引更新。没有监听能力的客户端需发送标准 `workspace/didChangeWatchedFiles` 或扩展通知 `vyx/refreshWorkspaceIndex`，否则未通知的外部磁盘改动不能保证即时可见。
## 源码调试与 Debug Adapter Protocol：`dap`

```sh
vyxc src/main.vyx -g --emit=exe -o hello    # Windows 可用 hello.exe，自动生成 hello.exe.pdb
vyxc build --debug --target app            # 项目生成带调试信息的宿主可执行产物
vyxc run --debug --target app
vyxc dap                                   # 默认官方原生 LLDB DAP
vyxc dap --probe --debugger lldb           # 对实际适配器做 initialize/disconnect 握手
vyxc dap --debugger lldb --adapter /path/to/lldb-dap
vyxc dap --debugger gdb --adapter /usr/bin/gdb
```

`-g`（`--debug`）生成原生 LLVM 调试信息，而非仅保留函数符号：源文件、行/列、词法作用域、函数名/参数及局部变量、原生标量、指针/引用、数组与具体记录成员布局；在 Windows MSVC ABI 输出 CodeView 并原子发布 PDB（项目产物清单列出 PDB sidecar），Unix 使用 DWARF。无 `-g` 的编译不产生这些调试记录。调试信息表示在具体机器指令地址处仍可用的变量；受优化、泛型/不透明类型及 lowering 影响，不保证还原所有语言高级对象。GPU/Wasm 项目调试不属于该命令的原生适配范围。GNU Windows ABI 选择 DWARF，MSVC ABI 选择 CodeView。Apple Mach-O 的直接 `link -g` / `--emit=exe -g` 在临时对象清理前调用 `dsymutil` 生成 `<output>.dSYM`；通过 `VYX_DSYMUTIL` 指定工具。程序与 dSYM 在输出卷内发布，普通重命名失败时尝试回滚旧产物，并保留含未知文件的旧调试包（不声称跨文件系统事务原子性）。macOS 项目的可执行文件与动态库在 debug 构建时也生成独立 dSYM；产物清单以 debug-symbol 角色记录每个成员的 `relative_path`、SHA-256 和字节数，`--output-dir` 保留完整嵌套目录。增量构建可独立恢复缺失的 dSYM 文件。Apple ARM64 已离线验证真实可执行文件、dylib 和 dSYM UUID/行表；Apple 本机调试仍需要实际系统验证。

`vyxc dap` 继承客户端二进制 stdio、隔离并监督适配器进程生命周期，并运行实际原生 [LLDB DAP](https://lldb.llvm.org/use/lldbdap.html) 或支持 Python DAP 的 [GDB](https://sourceware.org/gdb/current/onlinedocs/gdb.html/Debugger-Adapter-Protocol.html)。调试器负责 [标准 DAP](https://microsoft.github.io/debug-adapter-protocol/overview.html) 的请求、事件与能力协商以及实际进程控制，并非伪造堆栈/变量。`--adapter PATH` 可显式选择调试器路径；亦可使用 `VYX_LLDB_DAP`、`VYX_GDB`。`--probe` 在独立管道中执行真实标准 initialize/disconnect 握手，并输出安装的适配器 capability JSON；只有真正 initialize/disconnect 响应才报告协议可用；无 debuggee 的探测退出状态单独记录（部分原生适配器在该路径异常退出），真实 launch/attach 仍须独立验证。Windows 使用可读取 PDB 的 LLDB。部分官方 LLVM 22.1.0–22.1.4 有跨 DLL CRT 文件描述符启动崩溃（0xC0000409，[LLVM issue #193971](https://github.com/llvm/llvm-project/issues/193971)，22.1.5 已修复）；缺少 LLDB 对应 Python DLL 时 Windows 返回 0xC0000135，单纯升级 Vyx 并不能让这两个外部问题消失。`vyxc dap` 优先使用明确指定的适配器，其次 SDK 的 `<SDK>/tools/debugger/lldb/bin/lldb-dap.exe`，再查 Clang/PATH；Windows 检查实际 PE 导入的 `pythonXY.dll` 或 `python3.dll` 稳定 ABI 与宿主架构，并在独立调试器子进程中选用 SDK 私有 Python、可选 `VYX_LLDB_PYTHON_HOME`、标准安装或已安装的 UV Python（不修改全局 PATH）。两个 Windows 错误都有具体诊断。若真实 disconnect 已成功响应但适配器仍异常结束，`cleanExit` 与退出状态会如实报告，不能把协议握手成功当作进程正常退出。构建发行包时可明确提供经 `tools/dap/windows_bundle.py verify` 校验的 `VYX_DAP_BUNDLE`，将完整调试器和匹配 Python 运行库纳入 SDK；安装验收会真实执行 DAP probe 和 launch/attach/断点测试。未提供该包的 SDK 仍可使用正确安装的外部调试器。Linux 可使用带 DAP 的 GDB（如 15+），macOS 需要可执行的 LLDB-DAP 与正确安装的 Apple SDK，具体平台的 launch/attach 仍取决于调试器和调试权限。

编辑器先启动适配器，将 `initialize`、`launch`（或 `attach`）、`setBreakpoints`、`configurationDone` 等请求发送给它；典型启动请求参数示例：

```json
{"program":"/absolute/path/to/hello","cwd":"/absolute/path/to/project","args":[],"stopOnEntry":false}
```

LLDB/GDB 的扩展启动参数见各自文档。真实测试由 tests 目录中的 `dap.py` 独立客户端验证 source breakpoint、条件断点、thread、stack、scopes、variables、evaluate、step、continue、launch/attach 与退出/分离。若拥有可用调试器，可在编译器 CMake 测试配置时传入 `-DVYX_DAP_BACKEND=lldb -DVYX_DAP_ADAPTER=/absolute/path/to/lldb-dap`（或 `gdb`），然后 `ctest --test-dir build -R '^driver\.dap$' --output-on-failure`。`driver.lsp`、`driver.lsp_polish`、`driver.lsp_concurrency` 和 `driver.debug_info` 不需要安装调试器，默认进入测试。有 LLVM Mach-O 链接工具的 Linux 主机还执行 `driver.debug_cross` 与 `build.project_dsym` 离线产物测试。
