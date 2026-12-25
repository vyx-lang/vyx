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

`build -jN` 使用同一个依赖图调度就绪模块、目标及不同 ABI 任务；内部直接执行编译工具，不为每个作业启动脚本解释器。普通无环 Vyx 模块只执行一次前端得到接口与 LLVM IR，循环依赖仍分组等待完整接口。增量构建保留内容未变化的接口时间戳，私有实现修改无需让使用方重复编译。项目子编译默认各占一个 worker，避免与外层作业并行预算相乘。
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

产物导出使用 `--output-dir`，布局为 `dist/<triplet>/<target>/<filename>`。JSON 清单通过 `--artifact-manifest` 指定，未指定时多后端构建默认写入构建目录下的 `artifacts.json`。每条记录包含目标名、请求 ABI、工具链规范化 ABI、系统、产物类型、主产物路径和所有枚举产物的大小与 SHA-256；PTX 头文件（含 CUDA host 公共接口和 TMA TensorMap 编码头）、项目动态库依赖、Windows 导入库和部署的 SDK provider 也随对应目标导出。系统安装库及未声明的第三方动态依赖不自动打包。失败的构建不会写出本次成功清单。单个目标/ABI 的旧 `--artifact-file` 仍记录一个路径。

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
| 模块、属性和跨语言事实 | `deps`、`vyi`、`effects`、`dcib`、`dci-requests` |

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
