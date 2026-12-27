# Vyx

[下载 SDK](https://github.com/vyx-lang/vyx/releases/latest) · [语言设计](设计文档.md) · [项目与命令行](docs/projects.md) · [标准库](stdlib/README.md) · [从源码构建](docs/build.md)

Vyx 是一门用于系统编程的静态类型语言。编译器 `vyxc` 用 Vyx 编写，已经可以自举。它检查类型、借用与析构责任，再通过 MLIR 和 LLVM 生成原生代码。你可以从单个源文件开始，再用 `Vyx.toml` 组织模块、依赖和构建脚本。

```vyx
module app;

fn main() -> i32 {
    let greeting = String::from("你好，Vyx");
    let first = greeting[0];
    let name = greeting[9..];
    print("${first} · ${name}\n");
    return 0;
}
```

程序输出 `你 · Vyx`。`greeting[0]` 读取第一个 Unicode 标量，`greeting[9..]` 从 UTF-8 字节偏移 9 处开始借用原字符串，省去子串分配。切片端点必须是字符边界。详见[字符串与切片](stdlib/README.md#字符串与切片)。

## 安装 SDK

从 [Latest Release](https://github.com/vyx-lang/vyx/releases/latest) 选择宿主平台对应的压缩包和同名 `.sha256` 文件。下表列出编译普通原生程序需要的工具。项目模式还需要 CMake 3.20+ 和 Ninja。下方 Linux 和 macOS 的校验命令也会用到 CMake。

| 宿主 | SDK | 宿主工具 |
| --- | --- | --- |
| Windows x64 | [vyxc-windows-x86_64.tar.gz](https://github.com/vyx-lang/vyx/releases/latest/download/vyxc-windows-x86_64.tar.gz) | 在 x64 开发者终端使用 Clang、MSVC 工具链和 Windows SDK |
| Linux x86-64 | [vyxc-linux-x86_64.tar.gz](https://github.com/vyx-lang/vyx/releases/latest/download/vyxc-linux-x86_64.tar.gz) | CI 使用 Ubuntu 24.04，启动器默认查找 `clang-18`，归档使用 `llvm-ar-18` |
| macOS Apple Silicon | [vyxc-macos-arm64.tar.gz](https://github.com/vyx-lang/vyx/releases/latest/download/vyxc-macos-arm64.tar.gz) | Xcode 命令行工具 |
| macOS Intel | [vyxc-macos-x86_64.tar.gz](https://github.com/vyx-lang/vyx/releases/latest/download/vyxc-macos-x86_64.tar.gz) | Xcode 命令行工具 |

在下载目录执行以下命令。保持解压后的 `bin/`、`lib/`、`stdlib/`、`cmake/`、`runtime/` 和 `tools/` 在同一目录下，启动器按相对位置查找它们。下列 `PATH` 设置只影响当前终端。

**Windows · PowerShell**

```powershell
$file = 'vyxc-windows-x86_64.tar.gz'
$expected = ((Get-Content -Raw "$file.sha256") -split '\s+')[0]
if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $expected) { throw 'SHA-256 mismatch' }
New-Item -ItemType Directory -Path vyx-sdk -ErrorAction Stop
tar -xzf $file -C vyx-sdk
$env:Path = "$(Resolve-Path vyx-sdk/bin);$env:Path"
vyxc version
```

**Linux 和 macOS · Bash**

```bash
(
  set -eu
  case "$(uname -s)-$(uname -m)" in
    Linux-x86_64)  file=vyxc-linux-x86_64.tar.gz ;;
    Darwin-arm64)  file=vyxc-macos-arm64.tar.gz ;;
    Darwin-x86_64) file=vyxc-macos-x86_64.tar.gz ;;
    *) exit 1 ;;
  esac
  test "$(cmake -E sha256sum "$file")" = "$(cat "$file.sha256")"
  mkdir vyx-sdk
  tar -xzf "$file" -C vyx-sdk
) && export PATH="$PWD/vyx-sdk/bin:$PATH" && vyxc version
```

`vyxc version` 显示版本、完整提交、基准标签、宿主三元组和构建工具链。归档根目录的 `source-commit` 可用于核对源码。`transition/vN` 下的 `vyxc-seed-*` 供编译器自举使用，开发应用请选择 `build-<提交 SHA>` 下的 SDK。

## 运行第一个项目

```sh
vyxc new hello
cd hello
vyxc run
```

新项目包含 `Vyx.toml` 和 `src/main.vyx`。默认入口安静地返回 0。将 `src/main.vyx` 的内容替换为本文开头的程序，再执行 `vyxc run` 即可看到输出。

```sh
vyxc build -O2 -j4 --artifact-file program.txt
vyxc run -- one two
vyxc src/main.vyx --emit=ast -o hello.ast
vyxc src/main.vyx --emit=mir -o hello.mir
vyxc src/main.vyx --emit=mlir -o hello.mlir
vyxc help build
vyxc fmt --check
vyxc check
vyxc doc --format html -o api.html
vyxc lsp  # 编辑器 LSP stdio 服务
vyxc build --debug  # 生成原生调试信息
vyxc dap  # 原生 LLDB/GDB DAP
vyxc test  # 在清单中添加测试目标后运行
```

`program.txt` 记录产物的绝对路径。`--` 后的参数原样交给程序。单文件模式也能直接构建可执行文件，Unix 用 `vyxc src/main.vyx --emit=exe -o hello`，Windows 用 `vyxc src/main.vyx --emit=exe -o hello.exe`。

## 从代码开始读

| 你想做的事 | 入口 |
| --- | --- |
| 理解移动、借用与析构 | [所有权规则](设计文档.md#所有权借用与析构) · [借用与移动](tests/ownership.vyx) · [析构顺序](tests/destructors.vyx) |
| 写泛型、闭包和运算符 | [声明与组合](设计文档.md#声明与组合) · [参数包](tests/packs.vyx) · [闭包](tests/closures.vyx) · [重载](tests/overloads.vyx) |
| 使用包、脚本和增量构建 | [Vyx.toml 指南](docs/projects.md) · [编译器自己的项目](Vyx.toml) |
| 选择容器、并发、序列化、网络或图形库 | [标准库包索引](stdlib/README.md) · [Cacao 三角形](examples/cacao-triangle) · [Win32 康奈尔盒路径追踪](examples/cornell-box/README.md) |
| 编写 CUDA GPU Kernel、Warp 算子或 Tensor Core | [GPU 后端指南](docs/gpu.md) · [CUDA 宿主 API](stdlib/cuda/README.md) |
| 接入原生库 | [C ABI](设计文档.md#原生互操作) · [DCI 实例与契约](DCI.md) · [生产端工具](tools/dci/README.zh-CN.md) |
| 使用自定义属性、版本迁移和反射 | [Effect 与事实语义所有权](Effect.md) · [运行时反射](stdlib/std/README.md#反射) |
| 修改编译器或复现构建 | [自举与测试](docs/build.md) · [源码与回归用例地图](AGENTS.md#源码入口) · [性能基准](tools/bench/performance/README.md) |

## 编译器与发布

每次编译都有独立的 [CompilerSession](compiler/support/session.vyx)。前端沿 [AST 对象树](compiler/frontend/ast.vyx) 遍历声明、语句、表达式和[类型语法](compiler/frontend/type_syntax.vyx)。[类型解析器](compiler/types/resolve.vyx)在当前作用域中解析类型节点，各次泛型实例化共用语法树。[符号表](compiler/support/buffers.vyx)用 `SymbolId<T>` 区分函数、类型别名、局部绑定等声明，[模块索引](compiler/driver/index.vyx)用独立的 `ModuleId` 标识模块。

运行时、编译期和泛型维度共用[表达式求值入口](compiler/frontend/lower_expressions.vyx)，运行时路径构建带类型的 [MIR 指令](compiler/ir/instructions.vyx)和[控制流图](compiler/ir/mir.vyx)。每个函数用 [MirValue](compiler/ir/values.vyx) 记录 SSA 值的类型、借用来源和析构信息。[借用检查器](compiler/ownership/checker.vyx) 在优化前沿控制流检查所有权。检查通过后，[代码生成](compiler/codegen/lower.vyx) 把 [MIR 操作码](compiler/ir/operations.vyx) 降到 MLIR。`--emit=hir` 保留为未优化 MIR 的兼容入口。用 `vyxc help --json` 查看当前二进制实际接受的命令、参数和示例。

[母本工作流](.github/workflows/bootstrap.yml) 从冻结的 C++ 种子逐代构建并验证[过渡提交](bootstrap/lineage.txt)。[日常工作流](.github/workflows/build.yml) 下载清单中最后一个母本，验证固定点并用安装包重新构建编译器。四个平台通过后，分支构建发布到同一提交对应的 Release。拉取请求只验证。
