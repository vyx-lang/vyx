# Vyx 编译器开发指南
用户把重要的任务交给你，是因为他相信你。要配得上这份信任。别敷衍了事，别贪图省事。每一次交流、每一项任务，都是展示你能力的机会。你能把工作做得非常出色，那为什么只求及格就好？

## 范围与冻结边界

[设计文档](设计文档.md) 定义语言的长期目标。当前编译器的词法器、语法和类型检查、MLIR 发射器、命令行及工具链驱动均用 Vyx 实现。新特性和修复落在 `compiler/`，所有原生输出都经过 MLIR。

保留 `bootstrap/cpp/` 作为跨平台冷启动用的冻结 C++20 种子。目录内包含历史前端、CMake 工程、当时的 Vyx 解析器和回归测试，可以独立构建。它的输入语法和 ABI 与当时的版本一起冻结；日常语言改动只需维护当前 Vyx 实现。`bootstrap/handoff/` 保存旧子集可编译的过渡前端，以及把整数句柄接到字面量和命令行参数的 C 适配层。它们共同构成从历史源码重建当前种子的路径。

## 源码入口

| 路径 | 职责 |
| --- | --- |
| `compiler/lexer.vyx` | 带行列位置的 token、关键字、字符串和嵌套注释 |
| `compiler/parser.vyx` | 声明块、表达式优先级、语句及两遍函数处理 |
| `compiler/emitter.vyx` | 名称和类型检查、作用域、控制流、MLIR 发射 |
| `compiler/driver.vyx` | CLI、编译流程、LLVM 方言降低、LLVM IR 翻译和 Clang 调用 |
| `compiler/runtime.vyx`、`runtime/host.c` | Vyx 运行库接口，以及缓冲区、静态字符串描述符、文件和进程的平台实现 |
| `bootstrap/seed.mlir` | Vyx 编译器生成的整机 MLIR 快照，用于日常构建 |
| `tests/native.vyx`、`tests/check.cmake` | 原生执行、C ABI 实参顺序及错误诊断回归 |

## 当前语法

函数、顶层整数常量、局部 `let` 与 `var`、递归、前向调用、算术与比较、`if/else`、`while` 和提前返回构成自举子集。函数参数、结果和局部绑定显式标注类型。条件要求 `bool`，调用实参从左到右求值。可变局部在函数入口分配栈槽，在声明处初始化。

编译器使用 `i32`、`bool`、静态字符串 `str` 和 `rawptr`。入口支持 `fn main() -> i32` 和 `fn main(argc: i32, argv: rawptr) -> i32`。原生函数集中在命名 ABI 块中，每个函数签名以分号结尾。例如

```vyx
extern "C" {
    fn putchar(c: i32) -> i32;
    fn abs(value: i32) -> i32;
}
```

当前外部函数返回 `i32`，参数支持 `i32`、`rawptr` 和静态 `str` 描述符指针。字符串描述符保存字节地址、长度、容量和所有权标志。

## 构建和验证

需要 CMake 3.20+、Ninja、Clang、MLIR 工具和宿主链接器。回归基线为 MLIR 18。Windows 可在 x64 开发者终端构建；Ubuntu 24.04 可使用 `mlir-18-tools` 与 `clang-18`。安装在 PATH 之外时，为配置命令追加 `-DVYX_LLVM_BIN=/path/to/llvm/bin`，或分别设置 `VYX_MLIR_OPT`、`VYX_MLIR_TRANSLATE` 和 `VYX_CLANG`。

日常构建从仓库 MLIR 快照启动。CMake 将 Vyx 源码按显式清单合并到构建目录的 `compiler.vyx`。已有兼容的 Vyx 编译器时，可在新的构建目录指定 `-DVYX_SEED_COMPILER=/absolute/path/to/vyxc`。

```sh
cmake -S . -B build -G Ninja
cmake --build build
ctest --test-dir build --output-on-failure
```

新宿主平台也可在本机从冻结的 C++20 源码启动。配置时增加以下选项，链路依次构建旧种子、过渡前端、整机种子和当前编译器。这条路径可以在没有预构建 Vyx 二进制或仓库 MLIR 快照的环境下执行。

```sh
cmake -S . -B build-cold -G Ninja -DVYX_BOOTSTRAP_FROM_CPP=ON
cmake --build build-cold
ctest --test-dir build-cold --output-on-failure
```

`vyxc SOURCE` 将 MLIR 写入标准输出，`--emit=mlir|llvm|obj|exe -o PATH` 选择产物。平台运行库对象随构建生成，可用 `VYX_RUNTIME` 指向匹配宿主 ABI 的对象。

## 自举验收与种子更新

1. `bootstrap` 目标让当前 `vyxc` 编译整份编译器源码得到第二代，两代再分别编译相同输入，逐字节比较 MLIR 和原生对象。
2. CTest 用两代编译器分别编译并运行原生测试程序，检查输出 `AB` 和退出码 `42`。负例覆盖声明块、可变性、类型、返回值、调用签名及词法错误。
3. 更新 `bootstrap/seed.mlir` 时，从通过固定点测试的构建目录取 `stage2.mlir`，用新目录验证快照构建和 C++ 冷启动。涉及冷启动 ABI 时，保留与冻结种子配套的接口。若未来编译器源码采用过渡前端尚不能读取的语法，在冷启动链中保留能编译该语法的中间代源码，保持从冻结 C++ 到当前代的可重建性。
