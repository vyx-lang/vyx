# 从源码构建 vyxc

[首页与 SDK 安装](../README.md) · [项目构建](projects.md) · [开发指南](../AGENTS.md) · [版本清单](../bootstrap/lineage.txt)

开发 Vyx 应用只需安装对应宿主的 SDK 和工具。修改编译器、运行库或 MLIR 后端时，使用本页的 CMake 构建。以下命令从仓库根目录执行。

## 准备环境

```sh
git clone https://github.com/vyx-lang/vyx.git
cd vyx
git fetch --tags
```

请保留完整 Git 历史。已有浅克隆可先运行 `git fetch --unshallow --tags`。自举需要过渡提交的 Git 对象，版本生成还会读取可达标签。GitHub 的源码压缩包不含这段历史。

构建需要 CMake 3.20+、Ninja、Git、宿主 C/C++ 工具链、Clang、LLVM 和 MLIR **18** 的开发库与工具。已发布的历史母本可能仍需 oneTBB 开发包；当前并行运行库不链接 oneTBB。冻结的种子使用 C++20。配置时会查找 `mlir-opt`、`mlir-translate` 和 `llvm-ar` 或 `ar`。运行更多测试时还需要 Python 和对应的原生依赖。

| 宿主 | 与 CI 对齐的配置 |
| --- | --- |
| Ubuntu 24.04 x86-64 | 安装下列开发包，配置 CMake 时追加 `-DVYX_LLVM_BIN=/usr/lib/llvm-18/bin` |
| Windows x64 | 使用 x64 Developer PowerShell，确保 Clang、MSVC、DIA SDK 和 Windows SDK 可用。CI 的 conda 环境以 `Library` 为包前缀 |
| macOS arm64 / Intel | 使用 Xcode 命令行工具，`SDKROOT` 可取 `xcrun --show-sdk-path` 的输出。依赖架构应与当前终端一致 |

```sh
sudo apt-get update
sudo apt-get install -y git cmake ninja-build g++ clang-18 llvm-18 llvm-18-dev \
  lld-18 mlir-18-tools libmlir-18-dev libzstd-dev libtbb-dev
```

Windows 和 macOS 的 [CI 依赖配置](../.github/actions/host/action.yml) 使用 conda-forge 的 `mlir=18.1.8`、`llvmdev=18.1.8`、`llvm-tools=18.1.8`、`tbb-devel=2021.13`、`zlib`、`zstd` 和 `ninja`。将前缀的 `bin` 放入 `PATH`，设置 `CMAKE_PREFIX_PATH`，必要时显式传入 `-DMLIR_DIR=...`、`-DLLVM_DIR=...`、`-DTBB_DIR=...`。完整参数见[配置脚本](../.github/ci/configure.sh)。

## 使用已发布的母本

母本是能够编译当前源码的上一代编译器。日常开发建议复用与当前分支及宿主匹配的母本。下载脚本需要 Bash、GitHub CLI、CMake 和 tar，GitHub CLI 需能从仓库读取 Releases。在仓库根目录选一个尚未使用的下载目录。

**Linux 和 macOS**

```bash
bash .github/ci/seed.sh "$PWD/build-seed"
cmake -S . -B build -G Ninja \
  -DVYX_SEED_COMPILER="$PWD/build-seed/bin/vyxc" \
  -DVYX_SEED_RUNTIME="$PWD/build-seed/lib/vyx_runtime.a"
```

**Windows** 在已加载 x64 开发者环境的 Git Bash 中执行。

```bash
bash .github/ci/seed.sh "$PWD/build-seed"
seed=$(cygpath -am "$PWD/build-seed")
cmake -S . -B build -G Ninja -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
  -DVYX_SEED_COMPILER="$seed/bin/vyxc.exe" \
  -DVYX_SEED_RUNTIME="$seed/lib/vyx_runtime.a"
```

[下载脚本](../.github/ci/seed.sh) 读取[母本清单](../bootstrap/lineage.txt)，验证标签、祖先关系、校验和、`source-commit` 和归档中的 `lineage.txt`。已经有对应的压缩包和校验文件时，可将其所在目录作为第二个参数。下载只做一次，后续可复用构建目录。

## 从冻结的种子重建

要验证完整历史链，请改用未配置过母本的新构建目录。以下示例使用 `build-full`。

```sh
cmake -S . -B build-full -G Ninja
cmake --build build-full --parallel 4
ctest --test-dir build-full --output-on-failure -R '^bootstrap[.]fixed_point$'
```

默认配置从首个过渡提交的冻结 C++ 种子启动，按 SHA 逐代提取源码并用上一代编译器构建。每代链接自己的运行库。macOS 在提取出的 v3、v4 源码中应用 [Darwin 兼容补丁](../cmake/darwin-host.patch)，对应的 macOS 母本归档也保留补丁。历史标签保持原样。用 `-DVYX_BOOTSTRAP_FROM_SNAPSHOT=ON` 可以从最早一代的 MLIR 快照启动。

## 验证当前编译器

使用已发布母本配置的 `build` 目录时执行以下命令。完整历史构建则把目录换成 `build-full`。

```sh
cmake --build build --parallel 4
ctest --test-dir build --output-on-failure -R '^(bootstrap[.]fixed_point|driver[.](options|version)|language[.](native|stage2))$'
ctest --test-dir build -N
```

- `bootstrap.fixed_point` 逐字节比较两代编译器生成的 MLIR 与原生对象。构建树中的第二代入口是 `build/vyxc_stage2`，Windows 加 `.exe`。
- `bootstrap.sessions` 交错运行两个编译会话，核对语法树、目标配置、语法位置恢复和 MIR。测试清空词法表后再次解析类型和求值，检查符号表扩容、同名遮蔽和两层探测回滚，并检查同名重载的形参身份。对同一份泛型声明重复绑定时，分别验证类型、常量、寿命、参数包和 `where` 约束的作用域。方法签名测试清空词法输入后修改默认值表达式，复核独占接收者的寿命、默认值和返回类型。声明索引测试清空词法表并覆盖普通 `impl` 的词法叶，只在树上改动函数名、方法名和返回类型，检查编译期查找、实现约束、可见性和静态声明。协议测试清空词法表并覆盖声明头的词法输入，再从树上绑定父协议、方法签名、关联类型和常量。文件绑定测试清空词法输入并覆盖声明关键字，再从树上的新名字登记别名、常量和静态变量，验证常量求值与作用域隔离。布局测试在登记前清空词法表并覆盖所有词法叶，修改树上的记录名、字段名、载荷类型、基项和方法名，再检查生成的布局、约束、嵌套参数和静态初始化表达式。调用测试把语法位置留在文件结尾，修改数组元素的类型节点，检查泛型实参和 `sizeof` 同时采用新的元素类型。反例覆盖函数和类型别名、协议和成员、编译期和运行时绑定、重载组和签名、编译期方法计划和运行时方法、形参和局部变量、泛型形参与寿命形参、结构体字段与枚举载荷、DCI 导入绑定与记录声明、DCI 布局和调用图节点的 ID 混用。用 `bootstrap.vec` 验证嵌套调用与四线程的存储隔离。
- `bootstrap.borrow` 单独编译[借用检查器](../compiler/ownership/checker.vyx)，直接输入控制流图，验证同名遮蔽、重复检查、交错查询与重新赋值后的借用范围，并确认误传参数 ID 会在编译时被拒绝。
- `bootstrap.project_fixed_point` 用 [Vyx.toml](../Vyx.toml) 检查项目模式自举。`language.native` 与 `language.stage2` 检查各代的原生程序输出和退出码。
- 用 `ctest --test-dir build --output-on-failure -R "^docs[.]"` 检查文档。[docs.links](../tests/docs_links.py) 按 Git 跟踪的文件名核对链接、标题和标准库索引。新文档请先加入 Git 暂存区。[docs.examples](../tests/docs_examples.py) 用第二代编译器构建并运行文档示例，核对 CLI 命令和 `--emit` 产物清单。两项检查需要 Python，示例还需要 Ninja。
- 用 `ctest --test-dir build --output-on-failure -j2` 运行已注册的测试。注册列表取决于工具和宿主。Python 3.12、`jsonschema`、libclang、Rust/Cargo、SQLite、OpenSSL、curl 和 nghttp2 等依赖见[日常工作流](../.github/workflows/build.yml)。GPU、设备和可选数值库另有运行条件。
- Rust 成员位码需要与 rustc 的 LLVM 版本兼容的 Clang。CI 在 Linux 为 Rust 1.85 选择 `-DVYX_TEST_RUST_CLANG=/usr/lib/llvm-19/bin/clang`。编译器本身始终使用 MLIR 18。

## 多线程编译与性能诊断

```sh
vyxc main.vyx other_part.vyx --jobs 4 --emit=exe -o app
vyxc main.vyx --jobs 4 -O2 --emit=opt-mlir -o main.mlir
vyxc opt main.mlir --jobs 4 --input mlir --passes 'builtin.module(func.func(cse))' --emit=mlir -o result.mlir
vyxc build --target app -j8 -O2
```

- 直接编译的 `--jobs N` (`-jN`) 为词法分析、大函数所有权检查和 MLIR 优化各阶段设置有界 worker 数量（1–64）；这些阶段不重叠。默认每阶段最多两个。`VYX_FRONTEND_JOBS` 与 `VYX_MLIR_JOBS` 可分别设定缺省值，显式 `--jobs` 优先。独立文件可并行解析词法，结果按原始文件顺序导入；重复模块扫描复用词法快照。符号作用域仍按原顺序解析。大函数中的独立借用约束可按区间同时遍历不可变的控制流和借用数据，最后按原顺序报告首个违规；小函数保留直接检查，避免启动开销。
- MLIR 函数级优化可并行，模块级全局分析、LLVM 目标代码生成及外部链接器保持各自的执行模型。该预算不限制外部 Clang 或平台链接器内部自行创建的线程。`VYX_COMPILER_PROFILE=1` 在 stderr 输出实际前端阶段耗时和词法 worker 统计；`VYX_MLIR_TRACE=1` 输出 Pass 耗时，`VYX_MLIR_TRACE=workers` 额外记录实际执行函数 Pass 的不同线程数、并发峰值和 Pass 总次数，仅用于诊断。
- 项目 `build -jN` 限制 DAG 中同时运行的就绪作业，子编译默认分配单 worker，有效避免嵌套过度并行。无环模块可以一次前端同时发布 VYI 和 LLVM IR，按内容更新接口；循环模块组成 SCC 后仍确保所有成员接口在实现编译前就绪。
- 验证项 `build.compiler_parallel_frontend`、`build.compiler_parallel_ownership`、`build.compiler_symbol_index`、`build.mlir_parallel`、`build.compiler_project_dag` 和 `build.project_fused_frontend` 检查跨线程数确定性、符号遮蔽与回退、诊断顺序、实际 MLIR worker 以及增量构建依赖。

性能对照脚本 `tests/compiler_self_benchmark.py` 可对同一组当前编译器源码交替运行新旧编译器，并逐字节核对生成的 MLIR。旧编译器快照应包含匹配的运行库与 MLIR SDK 动态库。
## 发布与排错

[母本工作流](../.github/workflows/bootstrap.yml) 在相关清单、构建脚本或工作流变更时运行，也能手动触发。母本归档名包含完整过渡 SHA 和宿主平台，发布到 `transition/vN`。重跑保留已有文件，只补缺失平台。

日常工作流从对应 Release 获取母本。四个平台分别验证并[运行解包后的 SDK](../.github/ci/test-sdk.sh)，分支构建通过后统一发布为 `build-<完整 SHA>`。只有发布时仍为 `main` 顶端的提交会成为 Latest。`vyxc version` 的 `0.N.D` 中，`N` 来自最近可达的 `transition/vN`、`VN` 或 `vN` 标签，`D` 是之后的提交数。

| 现象 | 先检查 |
| --- | --- |
| 找不到过渡提交或版本显示 `0.0.0` | 仓库是否为浅克隆，标签和清单中的提交是否可达 |
| 获取母本时报告标签或 SHA 不匹配 | 核对当前分支的清单、宿主和过渡标签。新增阶段要先发布对应母本 |
| CMake 找到错误版本的 MLIR | 检查 `VYX_LLVM_BIN`、`MLIR_DIR`、`LLVM_DIR` 以及构建目录中的缓存 |
| 找不到运行库或后端动态库 | 发布包应从 `bin/vyxc` 或 `bin/vyxc.exe` 启动。检查是否遗留 `VYX_RUNTIME`、`VYX_MLIR_LIBRARY`、`VYX_STDLIB` 覆盖 |
| 能运行单文件，项目扫描失败 | 检查每份项目源码的 `module`、清单中的 `sources` 和目标的 `deps` |
