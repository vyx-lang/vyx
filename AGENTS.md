# Vyx 编译器开发指南
用户把重要的任务交给你，是因为他相信你。要配得上这份信任。别敷衍了事，别贪图省事。每一次交流、每一项任务，都是展示你能力的机会。你能把工作做得非常出色，那为什么只求及格就好？

[首页](README.md) · [源码构建](docs/build.md) · [项目与命令行](docs/projects.md) · [标准库](stdlib/README.md) · [DCI](DCI.md) · [Effect](Effect.md)

## 整机自举

[设计文档](设计文档.md) 定义语言的长期目标。当前编译器的词法器、语法和类型检查、MLIR 发射器、命令行及工具链驱动均用 Vyx 实现。新特性和修复落在 `compiler/`，所有原生输出都经过 MLIR。

默认构建读取当前提交的 `bootstrap/lineage.txt`。空清单从冻结的 C++20 种子启动；有过渡提交时，按完整 Git SHA 从旧到新提取源码，逐代构建并检查固定点，最后用最近母本的 Stage 2 编译当前工作树。根提交使用自己的 `bootstrap/cpp/` 和 `bootstrap/handoff/`，每代链接该代源码中的运行库。获取仓库时保留完整历史。

### 编译器版本

`vyxc version`、`vyxc --version` 和 `vyxc -V` 显示构建时的版本、完整 Git 提交哈希、基准标签、宿主三元组及 LLVM、MLIR、Clang、CMake 的版本。查询不需要源码仓库或外部工具。切换项目目标不会改变宿主信息。

版本为 `0.N.D`。由 `git describe` 选择当前提交可达的最近大版本标签 `transition/vN`、`VN` 或 `vN`，`D` 是该标签之后到当前提交的提交数。例如 `transition/v3` 本身为 `0.3.0`，其后第 82 个提交为 `0.3.82`。版本只计提交，未提交的修改不会递增。获取完整历史和标签才能得到完整版本。找不到基准标签时显示 `0.0.0`，无法取得的标签或哈希显示 `unknown`。

CMake 自举和两个 `Vyx.toml` 项目共用 `cmake/CompilerVersion.cmake`，在构建目录内从 `compiler/driver/version.vyx.in` 生成 `compiler-version.vyx`。构建时重新检查提交和标签，信息相同则保留文件时间戳。用 `driver.version` 和 `bootstrap.project_fixed_point` 验收。

### 分支和过渡提交

- `bootstrap/v1` 收录冻结 C++ 路径能够从源码引导的变更，清单为空。`transition/v1` 标记经这条路径验证、可作为下一阶段母本的提交。首个母本为 `4c67393d5f82c825b50b5d872ba2dc2bc7579960`。
- `main` 独立开发，清单最后一行是当前母本，前面的行是从 C++ 开始的全部过渡提交。日常提交和功能发布均不增加自举阶段号。
- 当变更开始需要当前母本尚不能解析的语法或语义时，先在仍兼容的线上提交并验证能处理新源码的编译器。将这个最后兼容的提交标记为下一份过渡提交，再在下一代清单末尾追加它的完整 SHA。先提交编译器能力，再提交依赖该能力的编译器源码。
- `bootstrap/v2` 使用 `transition/v1` 为母本，`transition/v2` 标记交接点 `75cda47f98883bdb05b383ba67d908488705c47f`。
- `bootstrap/v3` 使用 `transition/v2` 为母本，`transition/v3` 标记交接点 `ab9daeeb9cb44737c93a87ce123fd70bf1512f67`。母本构建当前运行库、第一代编译器和临时 SDK。第一代经临时 SDK 生成发布 SDK，按值 C 调用采用当前的 MLIR 降低。两代的固定点检查使用发布 SDK。`bootstrap/runtime/` 的旧兼容实现以 v3 过渡提交为准。保留旧分支、过渡标签和祖先提交。
- `bootstrap/v4` 使用 `transition/v3` 为母本，`transition/v4` 标记交接点 `adfaf6ca0d203f4c67c70a3f2a4c46e409dde73c`。从这一代起，编译器可以使用标准库 `String` 和 `&str` 字节切片。构建会自动选择母本配套的运行库。旧构建目录若曾手动设置 `VYX_SEED_RUNTIME` 指向 v3，重新配置时用 `-U VYX_SEED_RUNTIME` 清除覆盖，避免混用两种字符串 ABI。
- [发布母本](.github/workflows/bootstrap.yml) 在 `main` 的母本清单、工作流及其列出的宿主配置或自举脚本变更时启动，也可在 Actions 手动运行。首次发布从冻结的 C++ 种子按顺序构建所有过渡提交，逐代验证固定点，在各自的 `transition/vN` 标签下发布母本和 SHA-256 校验文件。重跑保留已发布的内容。新增阶段时将过渡标签与清单一同推送。
- [日常构建](.github/workflows/build.yml) 在分支推送、拉取请求和手动运行时读取当前清单的最后一行，核对过渡标签和祖先关系，从 Releases 下载对应 SHA 的母本并核对校验和、源码提交及母本链。传入 `VYX_SEED_COMPILER` 和 `VYX_SEED_RUNTIME` 后只构建当前提交。缺包时会报错，首次发布及新增阶段的主线推送会等待母本就绪。
- Rust 成员契约的位码需要与 rustc 配套的 Clang。CI 使用 Rust 1.85 和 `-DVYX_TEST_RUST_CLANG=/usr/lib/llvm-19/bin/clang`，仅为 Rust 成员和 Cargo 测试切换工具。编译器和 SDK 使用 LLVM/MLIR 18，C++ 原地构造测试还需要对应的 `libclang-18-dev`。
- 两条工作流在 Linux x86-64、Windows x86-64、macOS arm64 和 macOS x86-64 上分别原生构建。母本的归档名同时包含提交 SHA 和宿主平台，新增平台只补传缺少的文件。每个母本都要解包并实际编译执行一个程序。
- 在 macOS 上，CMake 只对构建目录内解出的 v3、v4 源码应用 [Darwin 兼容补丁](cmake/darwin-host.patch)，以启用文件锁声明并避免持有全局缓存的独占借用调用符号解析器。对应的母本包内含同一份补丁。原始 Git 提交和过渡标签保持不变。
- 固定点、宿主测试和安装包验证通过后，分支构建将四个 SDK 发布到同一个 `build-<完整提交 SHA>`。Windows 入口是 `bin/vyxc.exe`，在具备 Clang 和 MSVC 工具链的 x64 开发者终端使用。Unix 入口是 `bin/vyxc`，macOS 需安装 Xcode 命令行工具。项目模式使用 CMake 和 Ninja。仅当前 `main` 的产物标记为 Latest，拉取请求只做验证。
- 手动复现日常构建时在仓库根目录运行 `bash .github/ci/seed.sh /tmp/vyx-seed`，配置 CMake 时传入 `-DVYX_SEED_COMPILER=/tmp/vyx-seed/bin/vyxc -DVYX_SEED_RUNTIME=/tmp/vyx-seed/lib/vyx_runtime.a`。Windows 使用 Git Bash，传给 CMake 的编译器路径要加上 `.exe`。本地默认构建保留从源码逐代重建能力。

按[设计文档](设计文档.md)的表格顺序逐行验收。“值与类型”已验收绑定、编译期标量常量、标量、字面量与转换、原语字符串、拥有型字符串、数组与元组、类型名与函数类型、指针与布局。“声明与组合”和“所有权、借用与析构”按下表定位回归用例。新增语法或调整类型规则时，同时验收合法程序的行为与非法程序的诊断。

| 设计项 | 验收入口（位于 [`tests/`](tests)） |
| --- | --- |
| 记录、类与枚举 | [`records.vyx`](tests/records.vyx)、[`classes.vyx`](tests/classes.vyx)、[`class_nested.vyx`](tests/class_nested.vyx)、[`class_bases.vyx`](tests/class_bases.vyx)、[`class_virtual.vyx`](tests/class_virtual.vyx)、[`enums.vyx`](tests/enums.vyx) |
| 函数、默认与命名实参、重载及运算符 | [`arguments.vyx`](tests/arguments.vyx)、[`overloads.vyx`](tests/overloads.vyx)、[`dynamic.vyx`](tests/dynamic.vyx) |
| 泛型、协议、静态与动态派发 | [`type_generics.vyx`](tests/type_generics.vyx)、[`const_parameters.vyx`](tests/const_parameters.vyx)、[`packs.vyx`](tests/packs.vyx)、[`bounds.vyx`](tests/bounds.vyx)、[`traits.vyx`](tests/traits.vyx)、[`dynamic.vyx`](tests/dynamic.vyx) |
| 函数值、捕获、自动派生 | [`callables.vyx`](tests/callables.vyx)、[`closures.vyx`](tests/closures.vyx)、[`derive.vyx`](tests/derive.vyx) |
| 复制、共享与独占借用、转移、显式克隆、方法接收者 | [`ownership.vyx`](tests/ownership.vyx)、[`clone.vyx`](tests/clone.vyx)、[`methods.vyx`](tests/methods.vyx)、[`record_fields.vyx`](tests/record_fields.vyx) |
| 离开作用域、聚合与临时值、控制流汇合 | [`defer.vyx`](tests/defer.vyx)、[`destructors.vyx`](tests/destructors.vyx)、[`temporary_drops.vyx`](tests/temporary_drops.vyx)、[`branch_views.vyx`](tests/branch_views.vyx) |
| 跨函数视图、静态存储与全局缓存 | [`writebacks.vyx`](tests/writebacks.vyx)、[`check_modules.cmake`](tests/check_modules.cmake)、[`statics.vyx`](tests/statics.vyx)、[`combinations.py`](tests/combinations.py) |

两代编译器均运行 `check.cmake` 中的错误用例。原生程序与独立对象链接用于检查实际求值、所有权转移和清理次序。

整数字面量支持二、八、十、十六进制与整数后缀。省略后缀时按上下文确定类型，独立整数默认为 `i32`。显式整数转换保留目标位宽的低位，有符号值在拓宽时符号扩展。浮点转整数向零截断并饱和，NaN 转为零。编译期常量与运行期执行遵循同一套规则。Unicode 标量值可转为整数，`u8 as char` 始终得到有效码点。

`i128` 与 `u128` 支持原生 Vyx ABI、字面量、编译期求值、算术、位运算、转换和文本插值，Itanium 类型编码依次为 `n` 和 `o`。C 按值调用应使用目标已支持的 ABI 类型。混合整型运算取可容纳双方值域的类型，如 `i64 + u64` 得到 `i128`。`i128` 与 `u128` 同时参与普通运算时须显式统一类型。移位保留左操作数类型，右操作数按位宽取模。混合浮点运算保留已有 `f64`，或在 `f32` 遇到超过 24 位的整数时提升为 `f64`。后者仍按 IEEE 754 舍入。例如 `1i32 + 2.5f32 + 3i64` 的类型为 `f64`。

数值实参仅在形参能表示其整个值域时自动拓宽。`func(1i32)` 可以调用接受 `i64` 的函数。若同时重载 `func(i32)` 和 `func(i64)`，`func(1)` 选 `i32`，`func(1.0)` 得到无匹配重载的诊断。重载先比较精确匹配，再比较需转换的实参数量，非零且持平时报告歧义。没有后缀的可表示字面量也可按选中形参定型。用 `language.numeric_data` 验收运行时和编译期选择。

### 数学库与定形状数值运算

标准库的标量工具在 `stdlib/math/math.vyx`。项目使用 `std:math` 即可编译基础数学运算。按需加入 `std:numerics` 使用 GSL、LP64 OpenBLAS 和 SLEEF，`std:fft` 使用 FFTW，`std:ode` 使用 SUNDIALS 6。原生调用放在库内的非泛型函数中，公开接口用定形状类型检查维度。详见[数学库用法](stdlib/math/README.md)。设置 `VYX_NUMERIC_TESTS=numerics,fft,ode` 后运行 `build.numeric_sdk` 可以验收三个独立项目的链接和执行。

`stdlib/math/libm.vyx` 直接绑定系统数学库。`std.math` 用公开别名提供 `sin`、`cos`、`tan`、`acos`、`exp`、`log` 等函数的 `f32` 和 `f64` 重载。`std.numerics` 通过 `ElementwiseMath` 为定形状类型实现 SIMD 运算，并重新导出相同的函数声明。用 `tests/stdlib_math.vyx` 验收基础包独立使用，用 `tests/stdlib_numerics.vyx` 验收组合导入。

内建 `vector<T,N>`、`matrix<T,M,N>` 和 `tensor<T,D0,D1,...>` 支持 64 位及以下的整数和浮点元素。形状在编译期确定，可以使用常量形参。按行主序布局的值可用嵌套数组字面量初始化和索引。例如 `let m: matrix<f32,2,2> = [[1,2],[3,4]];`。相同形状和元素类型的值支持逐元素 `+`、`-`、`*`、`/` 和 `%`。

`data_zeros::<matrix<f32,2,2>>()` 构造全零存储，`shape_of(&m)` 返回各维长度的定长数组。`reshape::<vector<f32,4>>(&m)` 按行主序重新解释形状并返回独立的值。元素类型和总数都必须一致。维度包声明为 `const D:usize...`，可在 `tensor<T,D...>` 或 `tensor<T,D...,M,N>` 中展开。下标、秩、维度和批次形状由类型系统检查。

项目依赖 `std:math` 后用 `use std.math;` 导入标准库记录 `Vector`、`Matrix` 和 `Tensor`。例如 `let a = Matrix<f32,2,3>::from([[1,2,3],[4,5,6]]);`。每个记录只存放一个同形状的内建值。用 `as_raw()`、`as_raw_mut()` 借用，`into_raw()` 取出值。记录可通过普通 `impl` 扩展。

`a.transpose()` 返回转置矩阵，`a.matmul(&b)` 调用内建矩阵乘法。张量的这两个操作保留批次维度。向量转置得到单行矩阵。`dot(&rhs)` 对同形状的值按行主序求内积，`norm()` 返回用缩放平方和计算的 `f64` 欧氏范数。向量和矩阵用 `reshape::<R,C>()` 得到矩阵，张量用 `reshape::<D...>()` 得到张量。跨类别可用 `to_vector`、`to_matrix` 或 `to_tensor`。

`slice(start,end)` 和 `slice_mut(start,end)` 是左闭右开的借用视图。矩阵还提供 `row`、`column` 及其可变版本，列视图的步长等于列数。视图索引检查边界。`for x in a`、`for x in &a`、`for x in &mut a` 分别按行主序给出元素、共享借用和独占借用。用 `tests/stdlib_math.vyx` 和 `build.stdlib` 验收。

`matmul(a,b)` 检查内维度，张量以最后两个维度相乘，前导批维度须相同。`relu(a)` 逐元素取零与输入的较大值。`softmax(a)` 按最后一维先减最大值，再计算指数和归一化。`fma(a,b,c)` 为浮点标量或同型数据逐元素执行一次舍入的融合乘加。宿主目标用 MLIR Linalg、MemRef 和 Math 降低，可通过 `--emit=mlir` 检查。

`matmul_into(out,a,b)`、`relu_into(out,a)`、`softmax_into(out,a)` 和 `fma_into(out,a,b,c)` 接收指向定形状类型的裸指针。调用方保证缓冲区有效，输出与输入的存储互不重叠。`kind = "nvptx"` 下，在一维 CUDA 核函数中调用这些入口。矩阵乘法和逐元素运算各用一个线程写入一个输出元素，Softmax 各用一个线程处理最后一维上的一行，超出形状的线程直接跳过。调用方分配设备内存并部署 PTX。用 `build.gpu_data` 验收 PTX、启动器和可用的 CUDA 设备。

### UTF-8 文本与字符串容器

内建 `str` 是不定长的 UTF-8 字节序列。字节前没有长度头，也不要求以零结尾。`&str` 和 `&mut str` 都是由数据地址和 `usize` 字节数构成的胖指针。前者可复制，后者独占借用。用 `as_ptr()` 读取首字节地址，空视图同样提供非空地址。不可通过这个只读地址修改内容，也不可在所有者释放或重新分配后继续使用。

`String` 是 `stdlib/prelude/String.vyx` 中的普通记录，私有字段 `storage` 使用 `stdlib/collections/vec.vyx` 的 `Vec<u8>`。编译器从 SDK 源码自动导入 `std.prelude` 的字符串类型。它们可以使用普通 `impl` 扩展。显式导入 `std.collections` 时共享同一个 `Vec<T>` 定义。用户模块里的其他名字不受隐式依赖影响。

对拥有型变量 `s`，`let r = &s` 推导为 `&String`，`let w = &mut s` 推导为 `&mut String`。这两种引用都只占一个指针。需要 `&str` 或 `&mut str` 时按借用权限转换为零拷贝视图。从 `&mut String` 或 `&mut str` 取得 `&str` 时会临时共享借用原内容。共享视图最后一次使用前，不能通过原引用写入，也不能把它移进另一个容器。形参为 `&T` 时，传入 `&s` 会推导出 `T = String`，传入字面量时 `T = str` 只能通过引用使用。对裸 `str` 进行布局查询或按值返回会产生编译错误。

字面量产生静态共享借用，含 `${表达式}` 的插值从左至右求值并生成独立的 `String`。文本、Unicode 字符、布尔和数字均可插值。比较和 `+` 共享借用具名文本，按 UTF-8 字节顺序比较或生成新字符串。`+=` 追加到可变的左操作数。

`String::new()` 创建空容器。`with_capacity(n)`、`capacity()`、`reserve(n)` 和 `try_reserve(n)` 按字节计量容量，预留参数为额外字节数。`push_str(&str)` 和 `push(char)` 追加有效文本。`clear()` 清空内容并保留容量。`into_bytes()` 移交向量，`String::from_utf8(bytes)` 校验后接管原分配，失败时用 `Err` 交还原向量。

`len()` 取字节数，`byte(i)` 返回 `Option<u8>`。`s[i]` 读取从零开始的第 i 个 Unicode 标量，越界会陷阱退出，`get(i)` 越界返回 `None`。字符下标需要从头扫描，连续遍历请使用 `chars()` 或 `for c in &s`，单次顺序遍历和 `char_count()` 的复杂度都是 O(n)。`for c in s` 消费拥有型字符串，借用迭代结束后仍可使用原容器。

`s[start..end]`、`s[..end]`、`s[start..]` 和 `s[..]` 借用左闭右开的字节范围。`s.slice(start, end)` 等价于第一种写法。端点须满足 `start <= end <= s.len()`，且均位于 UTF-8 字符边界。常量求值时非法范围会产生编译错误，运行时会触发陷阱。使用 `is_char_boundary(i)` 检查端点，或用 `get_slice(start, end)` 在无效时取得 `None`。`&mut s[start..end]` 和 `slice_mut` 提供独占视图，借用存续期间禁止冲突访问。

```vyx
var s = String::from("a界🌱");
let ch = s[1];                 // '界'
let part = s[1..4];            // "界"，共享原分配
let n = part.len();            // 3
str_make_ascii_uppercase(&mut s[..1]);
s += "!";                      // "A界🌱!"
```

通过 `&mut` 访问存有字符串引用的记录、元组或数组时，借用一个字段仍可修改可区分的其他字段。运行时下标可能相同，按重叠处理。通过共享引用访问时，内部的独占引用只能用于读取。编译期求值遵守同样的权限。

用 `tests/string_record.vyx`、`tests/string_borrows.vyx`、`tests/string_container.vyx`、`tests/string_slices.vyx`、`tests/comptime_text.vyx` 和 `tests/stdlib_vec.vyx` 验收。`tests/combinations.py` 连续 20 个种子覆盖四种聚合和五种取得共享文本视图的写法。`build.web.text_views` 在裸 Wasm32 上检查指针和长度的布局、字节范围、字符下标以及非法访问的陷阱。

数组支持动态索引与边界检查，元组使用位置投影。编译器逐成员跟踪静态投影的移动、析构和借用来源。类型别名可以前向引用，解析后保留借用的生命周期。

函数值可来自具名函数、已实例化的泛型函数或显式捕获的闭包。例如 `let add = [base](x: i32) { return base + x; };` 按值捕获 `base`。可复制的值复制进环境，拥有型值（如 `String`）直接移入环境。`[&x]` 共享借用，`[&mut x]` 独占借用，`[]` 表示无捕获。返回类型可显式写作 `-> T`，也可省略。有确定的函数类型上下文时可省略形参类型。借用捕获须在来源有效期内使用。

`fn(Args...) -> R` 可重复调用，调用时临时借用环境。闭包体只要有一条路径移出捕获或其拥有型字段，就会推导成 `fn_once(Args...) -> R`。例如 `let take = [s]() { s };` 捕获并交还一个 `String`。调用 `take()` 消费闭包，禁止再次调用或通过借用调用。具名函数和普通 `fn` 都可以按值交给 `fn_once` 形参。反向转换会报错。未调用就丢弃会释放所有捕获，调用后只释放实际留下的字段。用 `tests/consuming_closures.vyx` 与 `tests/check.cmake` 验收。

高阶函数可以用 `&fn(i32) -> i32` 借用回调，或用 `&mut fn(i32) -> i32` 独占借用并通过 `*f = next` 替换回调。两种引用都支持 `f(x)` 和 `x |> f()`。闭包用 `[&f]` 或 `[&mut f]` 捕获已有函数值，其寿命受原函数值和环境中借用的约束。`(f)(x)` 与 `f(x)` 一样可以重复调用。用 `tests/borrowed_callables.vyx` 验收借用调用、替换及捕获析构。

调用借用记录中的回调时，`self.callback(self.value)` 可以读取同一记录的其他字段。`&mut self` 方法也可以写 `self.callback(&mut self.value)`。从实参求值开始到调用结束，不能替换该回调或覆盖包含它的记录。

对于 `fn map<T,R>(value:T, f:fn(T)->R)->R`，`map(40, [](x) { x as i64 })` 从实参推导出 `x: i32`，再从闭包体确定 `R` 为 `i64`。回调写在前面也能从后面的实参获取类型，运行时仍按书写顺序各求值一次。可直接传入签名匹配的泛型函数或重载函数。多项重载同样匹配时须显式标注参数或返回类型。用 `tests/callback_inference.vyx` 验收。

项目依赖 `std:delegate` 后可导入 `use std.delegate;`。`Delegate<R, Args...>::bind(target)` 绑定具名函数或闭包，实例可以直接写成 `d(args...)`，支持零参数和 `void` 结果。委托拥有其目标，移动委托会移交析构责任，借用捕获仍受原来源的寿命约束。

`Event<Args...>::new()` 创建同步多播事件。`subscribe(handler)` 返回可复制的 `Subscription`，`emit(args...)` 按注册顺序各调用一次。参数包的 `args.clone()...` 逐项复制 `Copy` 值、共享引用或克隆实现 `Clone` 的拥有型值。最后一个监听器接收原值，单个监听器无需克隆。没有监听器时直接释放参数。多播不可复制的独占资源时可以传共享借用。只有一个接收者时可用 `try_emit_one(args...)` 直接移动任意载荷，成功返回 `None`，订阅数不等于一时返回 `Some((args...))` 并保留所有权。

`unsubscribe(token)` 仅在实际移除监听器时返回 `true`，过期或其他事件的令牌返回 `false`。`clear()` 与事件析构都会释放监听器。签名中的 `fn<'static>(Args...) -> R` 要求闭包环境中的借用具有静态寿命，允许移动拥有型捕获。用 `tests/stdlib_delegate.vyx`、`tests/packs.vyx` 和 `build.stdlib` 验证委托、参数包、通知顺序及释放。

## 指针、布局与堆对象

`*T` 保留目标类型，可复制、比较、跨 C FFI 传递，并可经 `as rawptr` 显式转换地址。`null` 随上下文生成 `rawptr` 或 `*T` 空指针，独立使用时默认为 `rawptr`。整数字面量零也可显式转换为指针。调用者负责裸指针目标的有效期。写入仍持有值的拥有型位置会先析构原值。

`p[i]` 等价于 `*ptr_offset(p, i)`，`p[i] = x` 写入同一个元素。索引为 `usize`，运行时按 `T` 的存储步长寻址。调用方负责边界、对齐和元素的初始化状态。用 `tests/pointers.vyx` 验收运行时读取、写入和覆盖析构。

结构体指针支持 `p[i].field`、`p[i].field = x`、`p[i].method()` 和嵌套字段。下标只求值一次，`&mut self` 直接修改目标元素。可以重复调用元素中的闭包。

`let v = p[i].view()`、`let r = &p[i]` 和 `let x = &mut p[i].field` 得到的借用可以跨语句使用。编译器跟踪指针复制、`ptr_offset`、地址转换和本地聚合字段中的指针来源。借用存续期间禁止对重叠位置的冲突访问，最后一次使用后可以重新写入。可区分的常量下标与不同字段允许独立访问。运行时下标和循环中可能累积的偏移按可能重叠处理。用 `tests/pointer_loans.vyx` 与 `tests/check.cmake` 验收。

`ptr_from_ref` 保留来源的借用权限与寿命信息。从输入引用取得指针后，可以按原引用的寿命契约返回派生借用。单独的裸指针形参没有可供返回的寿命，派生借用只能在函数内使用。需要关联外部拥有者时用 `ptr_borrow` 或 `ptr_borrow_mut`。调用者始终负责裸指针的有效期，包括编译器无法追踪的外部释放和别名。

`sizeof::<T>()` 和 `alignof::<T>()` 以字节为单位，`bitsizeof::<T>()` 以位为单位；三者均返回 `usize`，可用于静态断言。标量 `bool` 的表示为一位，存储占一字节。聚合的存储大小含目标 ABI 所要求的填充。

`new::<T>(value)` 返回指向已初始化对象的 `*T`。`new::<T>(value, allocate, release)` 使用指定回调。分配器签名为 `fn(usize, usize) -> rawptr`，释放器签名为 `fn(rawptr, usize, usize) -> void`。两个尺寸参数分别是完整分配的字节数与对齐，包含保存释放器所需的空间。`delete(p)` 对空地址无操作；对来自 `new` 的有效地址先析构载荷，再用保存的释放器释放整块内存。调用者负责对每次成功分配恰好释放一次。堆中保存的借用须具备静态寿命。

项目依赖 `std:core` 后可用 `use std.core;` 导入 `Pointer.vyx` 中的智能指针。`Box<T>::new(value)` 独占一个堆对象，支持 `get()`、`get_mut()` 和 `*` 借用访问。`into_inner()` 消费 `Box`，移出载荷并释放原分配。对实现 `Clone` 的 `T`，克隆 `Box` 会创建独立的堆对象。默认堆分配器遵守载荷的对齐要求。

`Rc<T>::new(value)` 创建单线程共享所有者。`clone()` 增加强引用，`downgrade()` 创建配套的 `Weak<T>`。`get_mut()` 需要唯一强引用和零个显式弱引用，`try_unwrap()` 只要求唯一强引用。最后一个强引用释放时立即析构载荷，控制块保留到最后一个弱引用释放。`Weak<T>::new()` 创建空弱引用，载荷释放后 `upgrade()` 返回 `None`。`Rc` 和 `Weak` 在访问控制块前检查创建线程。用 `tests/stdlib_pointer.vyx` 和 `build.stdlib` 验收析构、借用、超对齐、重入和跨线程诊断。

## 原生 ABI

Vyx 的 `class` 是 `struct`、`impl` 与 trait 的语法糖。基类按书写顺序成为记录字段，具体类型的借用使用普通字段投影。动态派发复用 trait 对象，所有权、析构和布局沿用记录规则。DCI class 的跨语言契约属于独立机制。

Vyx 原生符号在所有平台统一使用 Itanium 编码。自由函数编码参数类型，泛型实例还编码类型实参及模板签名，例如 `combine(i32, i32)` 为 `_Z7combineii`，`identity::<i32>(T) -> T` 为 `_Z8identityIiET_S0_`。类型别名展开，借用寿命在符号中擦除。`String` 使用普通记录的类型编码。元组、闭包等 Vyx 特有类型使用厂商扩展类型编码。可调用值以代码地址和环境地址表示。`extern "C"` 与 `main` 使用平台 C 符号，目标机决定字长、对齐、寄存器传参与对象格式。Windows 上的 C++ 调用方测试使用 Clang 的 Windows GNU 目标产生 Itanium 符号。

`export "C"` 定义 C ABI 入口。块内可定义多个函数，也可用 `export fn` 导出单个函数。

```vyx
export "C" {
    fn vyx_add(a: i32, b: i32) -> i32 { return a + b; }
    fn vyx_store(out: *i32, value: i32) -> void { *out = value; }
}
```

C 以函数名链接。Vyx 调用走同一函数的 Itanium 符号，跨模块使用 `pub` 控制。导出签名使用具体类型，支持整型、浮点数、对应 C `_Bool` 的 `bool`、裸指针和 `cfn`，结果也可为 `void`。每个 C 导出名在链接范围内须唯一。Windows 目标的对象文件携带 DLL 导出指令。

`extern "C"` 和 `export "C"` 支持按值传入和返回 `@[repr(C)]` 结构体。按值结构体须含有字段，字段可使用 C 对应的标量、裸指针、C 函数指针、有正长度的定长数组及其他 `repr(C)` 结构体。记录须可平凡析构，字段不得持有 Vyx 所有者或借用。含按值结构体的签名也支持以 `bool` 对应 C `_Bool` 参数和结果。

Vyx 按目标 ABI 计算按值记录的寄存器、栈参数与隐藏返回指针，导入、导出及 `cfn` 共用这套分类。当前分类涵盖 x86-64 System V 和 Windows、x86 的 System V 和 Windows 及 Darwin、Arm AAPCS 和 WebAssembly 基本 C ABI。其他目标的按值记录签名会得到诊断。`--emit=lowered-mlir` 输出 LLVM 方言和 ABI 属性。`vyxc opt --emit=llvm` 可翻译这份 MLIR。SDK 在 MLIR 18 翻译时写入 AAPCS64 浮点聚合的栈对齐，并将参数和返回属性带到调用点。`--emit=llvm` 直接得到完整 IR。用 `tests/check_abi.cmake` 链接独立编译的 C 对象验证双向调用，用 `tests/project_build.py` 验收动态库加载。

ARM32 的记录、元组及小数组入参逐字段写入局部存储，避免 LLVM 18 将分散的参数栈槽当作连续聚合读取。`language.itanium` 检查 Android ARM32 的 LLVM IR。找到 `qemu-arm` 或 `qemu-arm-static` 时，该测试还会执行与独立 C 对象链接的双向调用。

`extern "C"` 导入参数中的 `&str` 展开成两个连续的 C 参数 `const uint8_t *data, size_t length`。长度以字节为单位，子串直接传递起始地址和子串长度。C 应在调用期间按长度读取，不能按以零结尾的字符串解释。独占文本和拥有型 `String` 不可直接传入。更换旧文本 ABI 后请重新编译运行库、模块和使用旧声明的 C 对象。`tests/c_direct.c` 覆盖普通调用、变参和按值记录组合。

可在 `extern "C"` 块中导入带固定形参的变参函数，例如 `fn snprintf(dst: rawptr, size: usize, format: *u8, ...) -> i32;`。尾部实参按 C 默认规则提升，`f32` 转为 `f64`，`bool` 与小于 `i32` 的整数转为 `i32`。`extern_data::<T>("symbol")` 返回所链接 C 数据符号的 `*T`，由调用方保证 `T` 与符号的布局一致并遵守访问规则。`tests/c_direct.c` 验证独立 C 对象与 Vyx 的变参调用和数据访问。

`extern "system"` 用于以系统约定导入固定签名的函数。32 位 Windows x86 通过 `stdcall` 直接调用，支持整字宽标量、浮点数和裸指针。其他目标采用目标 C 调用约定。运行库用它直接调用 Windows TLS API，并通过 POSIX pthread 接口适配 Unix TLS。

## DCI 开放泛型与覆写

`vyxc --emit=dci-requests` 输出调用点的闭合参数、结果、原生符号和使用到的记录布局。C++ 形参包按顺序展开，零元素包也可实例化。消费方定义的 `@[repr(C)]` 结构体可以作为类型实参，可按值传递、返回并作为其他泛型记录的字段。字段可包含定宽标量、`isize`、`usize`、`rawptr`、定长数组和符合相同约束的内嵌记录。记录须可平凡析构且无借用；借用传参要求载荷的内存表示可以直接共享。

`tools/dci` 的 `close-functions` 交给独立的生产端编译器物化实例。生产端复核记录的尺寸、对齐和字段偏移。原生对象参与普通链接，程序运行时直接调用编译好的入口。`tests/dci_open_functions.py` 验收 C++ 类型包、C++ 和 Rust 的布局及双向传值。

`class-stub --class Meter --virtual Meter.read` 从测量契约生成 `MeterOverrides` 和 `override_Meter_with(state, ...)`。Vyx 可写 `class State : MeterOverrides`，用 `override fn read` 提供实现。Stub 创建真正的 C++ 子类并接管 Vyx 状态。构造失败返回 `None` 并释放状态，销毁基类句柄时释放原生对象及状态。原生调用期间同一实例的回调须串行。按契约选择可覆写的标量签名，基类须有可访问的构造和虚析构。

`rust-trait-stub --function dispatch` 根据目标函数的 `&dyn Trait` 或 `&mut dyn Trait` 形参生成 Vyx trait 和 `dispatch_with`。Vyx 可用 `impl Trait for State`，也可在 `class State : Trait` 中写 `override`。调用期间借用 Vyx 实例，原生 stub 用 rustc 编译 trait 实现并转发到 Vyx 方法。Vyx 的 class trait 基项只提供方法约束，存储仍来自类字段和数据基类。用 `language.dci_classes` 与 `language.dci_multilanguage` 验证。

## 源码入口

新增编译器源码时，按职责放入下列目录，并将相对路径加入 `compiler/sources.cmake`。`vyx_compiler_sources` 列出共同声明 `module vyxc.core;` 的源文件；`vyx_import_sources` 列出通过 `--module-source` 注册的模块文件。调用方用 `use` 导入所需模块。Vyx 模块名由源码中的 `module` 声明决定。

| 路径 | 职责 |
| --- | --- |
| [`compiler/frontend/lexer.vyx`](compiler/frontend/lexer.vyx) | 带行列位置的 token、关键字、字符串和嵌套注释 |
| [`compiler/frontend/ast.vyx`](compiler/frontend/ast.vyx) | 带类型的 AST 对象树、原始源码区间和定界符索引 |
| [`compiler/frontend/expressions.vyx`](compiler/frontend/expressions.vyx) | 表达式叶节点、分组索引、延迟片段和按求值顺序遍历子树 |
| [`compiler/frontend/type_syntax.vyx`](compiler/frontend/type_syntax.vyx) | 类型语法树、类型实参列表和数组长度、维度及包下标的表达式子树 |
| [`compiler/frontend/signatures.vyx`](compiler/frontend/signatures.vyx) | 函数、方法、闭包捕获、接收者、泛型形参、默认值与 `where` 约束的语法节点 |
| [`compiler/frontend/protocols.vyx`](compiler/frontend/protocols.vyx) | 普通实现块的方法和静态声明索引，以及协议和协议实现的父协议、方法与关联项语法节点 |
| [`compiler/frontend/records.vyx`](compiler/frontend/records.vyx) | 结构体、类、枚举和 DCI 记录的声明语法，包含嵌套声明、基项、字段属性、方法和变体载荷 |
| [`compiler/declarations/parameters.vyx`](compiler/declarations/parameters.vyx) | 从签名树绑定接收者、形参、参数包、寿命、默认值和返回类型 |
| [`compiler/frontend/async.vyx`](compiler/frontend/async.vyx) | 在模块合并前根据源文件的参数节点和返回类型树改写异步函数，保留限定类型名和原始诊断位置 |
| [`compiler/types/resolve.vyx`](compiler/types/resolve.vyx) | 类型节点到语义类型、外层借用及指向对象寿命的解析 |
| [`compiler/frontend/lower_expressions.vyx`](compiler/frontend/lower_expressions.vyx) | 运行时 MIR、常量、泛型维度和定形状类型共用的表达式求值入口 |
| [`compiler/frontend/parser.vyx`](compiler/frontend/parser.vyx) | 声明块、运行时操作数和后缀、语句及两遍函数处理 |
| [`compiler/frontend/pipeline.vyx`](compiler/frontend/pipeline.vyx)、[`compiler/evaluation/comptime_pipeline.vyx`](compiler/evaluation/comptime_pipeline.vyx) | UFCS 和管道调用向普通实参解析交付第一个实参 |
| [`compiler/codegen/emitter.vyx`](compiler/codegen/emitter.vyx) | 名称和类型检查、作用域及 MIR 构建 |
| [`compiler/driver/cli/`](compiler/driver/cli) | vyxc 命令和选项表、输出枚举映射、原生参数转发和构建请求 |
| [`stdlib/args/`](stdlib/args) | 进程参数快照、泛型命令行解析、校验、帮助、补全、JSON 和 man 页 |
| [`compiler/driver/driver.vyx`](compiler/driver/driver.vyx)、[`compiler/driver/opt.vyx`](compiler/driver/opt.vyx)、[`compiler/driver/link.vyx`](compiler/driver/link.vyx) | 命令分派、分步编译、LLVM 优化、目标链接和产物发布 |
| [`compiler/driver/modules.vyx`](compiler/driver/modules.vyx) | 模块声明索引、导入解析与接口读写 |
| [`compiler/frontend/tokens.vyx`](compiler/frontend/tokens.vyx) | `vyxc.tokens` 按源字节识别词法入口，解析上下文位于 [`compiler/frontend/parser.vyx`](compiler/frontend/parser.vyx) |
| [`compiler/types/identity.vyx`](compiler/types/identity.vyx) | `vyxc.types` 定义类型标识的取值范围、标量分类和引用判定 |
| [`compiler/driver/index.vyx`](compiler/driver/index.vyx) | `vyxc.modules` 按模块名和 token 区间查找编译单元，并将位置映射到源文件字节偏移 |
| [`compiler/generics/jobs.vyx`](compiler/generics/jobs.vyx)、[`compiler/generics/generics.vyx`](compiler/generics/generics.vyx) | `vyxc.jobs` 提供单态实例缓存和类型化的任务游标。`EmissionQueue` 按版本、协议、泛型、闭包、静态对象的顺序调度 |
| [`compiler/ownership/obligations.vyx`](compiler/ownership/obligations.vyx) | 在 MIR 构造时记录所有权约束，关联源位置，运行检查器并报告诊断 |
| [`compiler/ownership/checker.vyx`](compiler/ownership/checker.vyx) | 独立模块 `vyxc.borrow`，检查借用冲突、移动、生命周期、临时值和清理顺序 |
| [`compiler/ownership/flow.vyx`](compiler/ownership/flow.vyx) | `vyxc.flow` 保存分支、循环和异常清理边的局部所有权事实 |
| [`compiler/ir/instructions.vyx`](compiler/ir/instructions.vyx) | MIR 指令、目标操作区间和操作数验证 |
| [`compiler/ir/`](compiler/ir)、[`compiler/codegen/lower.vyx`](compiler/codegen/lower.vyx) | MIR 函数和模块、基本块验证与优化、向 MLIR 代码生成传递已验证的函数体 |
| [`compiler/codegen/mlir_sdk.vyx`](compiler/codegen/mlir_sdk.vyx)、[`runtime/mlir/`](runtime/mlir) | 目标操作描述、通过 MLIR C API 构造与优化、LLVM IR 翻译 |
| [`compiler/dci/`](compiler/dci)、[`runtime/mlir/unwind.vyx`](runtime/mlir/unwind.vyx) | DCIB 编解码、签名核对、布局及调用约定验证和原生异常清理 |
| [`compiler/support/buffers.vyx`](compiler/support/buffers.vyx)、[`stdlib/collections/vec.vyx`](stdlib/collections/vec.vyx) | 编译器缓冲区的稳定句柄和具名元数据表，连续存储及扩容由标准库 `Vec<T>` 提供 |
| [`runtime/memory.mlir`](runtime/memory.mlir) | 标量位转换 |
| [`compiler/declarations/records.vyx`](compiler/declarations/records.vyx)、[`compiler/declarations/methods.vyx`](compiler/declarations/methods.vyx)、[`compiler/traits/traits.vyx`](compiler/traits/traits.vyx)、[`compiler/generics/bounds.vyx`](compiler/generics/bounds.vyx) | 命名记录、方法解析、协议实现与泛型约束检查 |
| [`compiler/declarations/statics.vyx`](compiler/declarations/statics.vyx)、[`compiler/declarations/local_statics.vyx`](compiler/declarations/local_statics.vyx)、[`compiler/declarations/wasm_statics.vyx`](compiler/declarations/wasm_statics.vyx)、[`runtime/statics.vyx`](runtime/statics.vyx) | 静态存储、初始化与析构，以及函数局部静态量的并发初始化 |
| [`compiler/types/atomics.vyx`](compiler/types/atomics.vyx) | 类型化裸指针的原子读写、交换、比较交换和取旧值加法 |
| [`runtime/tls.vyx`](runtime/tls.vyx) | 系统 TLS 键及进程内唯一的线程身份 |
| [`runtime/async/scheduler.vyx`](runtime/async/scheduler.vyx)、[`runtime/async/`](runtime/async)、[`stdlib/tasks/platform/parallel.vyx`](stdlib/tasks/platform/parallel.vyx) | 工作线程分派、本地就绪队列、定时器、跨线程唤醒及本机上下文 |
| [`compiler/declarations/classes/`](compiler/declarations/classes) | 将类、组合基类、嵌套声明及虚方法映射到记录和 trait |
| [`compiler/traits/derive/`](compiler/traits/derive) | 按聚合字段生成 trait 方法及对应运算 |
| [`compiler/evaluation/`](compiler/evaluation) | 编译期求值、常量声明、模式匹配和循环 |
| [`compiler/types/arrays.vyx`](compiler/types/arrays.vyx)、[`compiler/types/tuples.vyx`](compiler/types/tuples.vyx)、[`compiler/types/aggregates.vyx`](compiler/types/aggregates.vyx)、[`compiler/ownership/member_lifetimes.vyx`](compiler/ownership/member_lifetimes.vyx) | 聚合布局、投影、部分移动和成员借用来源 |
| [`compiler/types/aliases.vyx`](compiler/types/aliases.vyx)、[`compiler/types/callables.vyx`](compiler/types/callables.vyx)、[`compiler/declarations/closures.vyx`](compiler/declarations/closures.vyx) | 类型别名、函数值、闭包环境的构造和析构 |
| [`compiler/codegen/abi.vyx`](compiler/codegen/abi.vyx)、[`tests/check_abi.cmake`](tests/check_abi.cmake) | Itanium 符号编码及独立 C、C++ 对象链接测试 |
| [`compiler/codegen/c_abi_layout.vyx`](compiler/codegen/c_abi_layout.vyx)、[`c_values.vyx`](compiler/codegen/c_values.vyx)、[`c_callbacks.vyx`](compiler/codegen/c_callbacks.vyx)、[`runtime/mlir/call_abi.vyx`](runtime/mlir/call_abi.vyx) | C ABI 分类、按值记录降低、回调及调用点属性 |
| [`compiler/types/pointers.vyx`](compiler/types/pointers.vyx)、[`compiler/types/layout.vyx`](compiler/types/layout.vyx)、[`compiler/codegen/heap.vyx`](compiler/codegen/heap.vyx)、[`runtime/heap.vyx`](runtime/heap.vyx) | 类型指针、目标布局查询、堆对象与默认分配器 |
| [`compiler/ownership/lifetimes.vyx`](compiler/ownership/lifetimes.vyx) | 函数签名中的生命周期、返回来源集合及调用点替换 |
| [`compiler/ownership/pointer_loans.vyx`](compiler/ownership/pointer_loans.vyx) | 裸指针来源、元素偏移和派生借用的冲突检查 |
| [`compiler/generics/generics.vyx`](compiler/generics/generics.vyx) | 函数模板、类型推导、单态实例缓存及按需发射 |
| [`compiler/types/scalars.vyx`](compiler/types/scalars.vyx)、[`compiler/types/casts.vyx`](compiler/types/casts.vyx)、[`compiler/evaluation/constant_values.vyx`](compiler/evaluation/constant_values.vyx) | 标量、显式转换和常量计算 |
| [`compiler/frontend/interpolation.vyx`](compiler/frontend/interpolation.vyx)、[`runtime/text.vyx`](runtime/text.vyx) | 插值词法、格式化、文本拼接与缓冲区增长 |
| [`compiler/types/text.vyx`](compiler/types/text.vyx) | UTF-8 校验、字面量、胖指针视图、零拷贝切片及标准库方法调用 |
| [`compiler/ownership/ownership.vyx`](compiler/ownership/ownership.vyx) | 所有者初始化状态、借用来源、控制流检查、自动析构 |
| [`compiler/support/session.vyx`](compiler/support/session.vyx) | `CompilerSession` 保存一次编译的状态。`CompilerSnapshot` 持有堆上的 `SuspendedSession` 并在离开作用域时释放，避免嵌套检查逐层在栈上保留整份状态 |
| [`compiler/support/runtime.vyx`](compiler/support/runtime.vyx)、[`runtime/host/`](runtime/host)、[`runtime/panic.vyx`](runtime/panic.vyx)、[`runtime/streams.vyx`](runtime/streams.vyx) | 文件、进程、SDK 加载及标准流 |
| [`compiler/support/diagnostics.vyx`](compiler/support/diagnostics.vyx)、[`compiler/types/diagnostics.vyx`](compiler/types/diagnostics.vyx) | 诊断位置、严重度、相关声明、类型拼写与修复建议 |
| [`compiler/project/toml.vyx`](compiler/project/toml.vyx)、[`runtime/vendor/tomlc99/`](runtime/vendor/tomlc99) | 项目配置、锁文件和目标参数的 TOML 解码 |
| [`bootstrap/seed.mlir`](bootstrap/seed.mlir) | 历史 MLIR 快照。当前清单的快照路径取自最早过渡提交，见 [lineage.cmake](cmake/lineage.cmake) |
| [`tests/native.vyx`](tests/native.vyx)、[`tests/check.cmake`](tests/check.cmake) | 原生执行、C ABI 实参顺序及错误诊断回归 |

编译器和宿主共用 `Buffers`。它用 `Vec<i32>` 存储连续的字和字节值，保留稳定的 `i32` 句柄、只读标记以及 MLIR SDK 回调所需的连续地址。表或缓冲区扩容后可继续用同一编号访问。原始地址只在对应缓冲区下一次修改前有效。`CompilerTable<T>` 用 `Vec<T>` 保存有名字的记录字段，供数组类型、记录实例、泛型实例和 MIR 函数查询。自举构建将标准库集合和缓冲区模块编译进宿主库，项目模式用 `std:collections` 依赖解析同一份源码。

符号表用 `SymbolTable<T>` 存放 `SymbolId<T>`。例如函数和类型别名分别使用 `SymbolId<FunctionInfo>` 和 `SymbolId<TypeAlias>`。用 `named` 按拼写逆序查找，用 `present` 检查是否命中，用 `same` 判断是否为同一条声明。同名遮蔽不会改变旧声明的身份。导入的记录通过 `SymbolId<DciRecordBinding>` 关联契约路径和导入块。按源位置查找声明时只在有序的导入表中二分查找，成员、布局与析构检查直接读取记录上的绑定。嵌套成员和属性形参都有各自的符号表。重载组按声明顺序保留签名，正常调用、编译期求值和历史版本迁移都传递 `SymbolId<OverloadSignature>`。`fork` 复制登记顺序并共享已有记录，试探期间需要修改的局部记录另行复制。`ModuleIndex` 使用独立的 `ModuleId`，临时作用域退出后不复用它的编号。

运行时局部绑定使用 `SymbolId<LocalBinding>`，编译期绑定使用 `SymbolId<CtBinding>`。调用、字段投影、迭代和作用域回滚保留各自的绑定类型。MIR 的 `BorrowProgram<LocalBinding>` 用同一类 ID 关联定义、使用、存储和静态借用。通过 `BorrowPlace::local` 建立局部存储访问，通过 `BorrowPlace::from_origin` 解码来源集合里的投影。借用分析的来源集合同时编码形参、投影和局部存储，取出正的存储根后用 `origin_binding` 校验记录种类并恢复局部绑定。

泛型形参和寿命形参分别登记到 `SymbolTable<GenericParameter>` 和 `SymbolTable<LifetimeParameter>`。`GenericBound` 分开保存形参身份和实例实参的位置。合并接收者与方法的实参时只调整位置。每次绑定同一棵声明树时重新建立作用域，避免同名形参串用。

前端在 `AstTree.records` 中按源码顺序索引文件级记录和 DCI 导入记录。嵌套记录只挂在所属类的成员节点下。内建记录在独立的语法根下建树，绑定时优先登记。记录声明的泛型、约束、基项、成员、方法签名和枚举载荷均由 `RecordSyntax` 提供。语义登记阶段通过节点定位诊断，不再扫描记录体。

结构体、类和 DCI 记录在收集声明时保存 `SymbolTable<FieldSyntax>`，包含字段名、属性、位置与类型树。计算具体布局时先放入组合基类，再按声明顺序生成 `RecordField`。枚举的每个变体使用 `SymbolTable<VariantField>` 同时保存载荷类型、名称、顺序和 Serde 选项。变体标签和载荷位置由声明决定，字段类型与借用寿命按实例解析。字段和变体通过 `*SerdeOptions` 引用对应属性。每个 `RecordDeclaration` 直接保存 `RecordLayout`，C ABI、DCI 和 MLIR 共用其中的 `repr(C)` 标志、字段对齐上限和最小对齐。

形参表 `SymbolTable<FunctionParameter>` 兼顾声明顺序和按名称查找，借用来源直接保留对应的形参身份。反射成员、DCI 调用图与布局、PTX 内核和包解析结果也在各自的符号表中按名查找。仅在借用来源编码和 ABI 替换表边界使用 `raw()`。`bootstrap.sessions` 检查扩容、同名遮蔽、嵌套回滚和错误种类的符号混用。

## 编译诊断

编译诊断写入标准错误。源码问题以 `文件:行:列` 开头，随后给出严重度、问题和源码位置。行和 UTF-8 字节列从 1 开始。能定位相关声明时附上 `note`，能给出具体修复时附上 `help`。类型不匹配显示期望类型和实际类型。模块合并和异步降低后的错误仍定位到对应源文件。

诊断编号由严重度前缀和四位十进制数字组成，分别显示为 `info[IXXXX]`、`warning[WXXXX]`、`error[EXXXX]`。同一类诊断的数字保持稳定，例如 `E0301` 表示类型不匹配。编译期文本下标越界使用 `E0304` 并区分字符与字节，切片范围或 UTF-8 边界错误使用 `E0305`。诊断定位在用户源码里使用下标或切片的位置。`@[discard]` 使用编号 `0501`，前缀由 `logLevel` 决定。`note` 和 `help` 附属于上一条主诊断。

在 `compiler/support/diagnostics.vyx` 的 `DiagnosticCode` 和 `diagnostic_number` 中分配编号。`00xx` 用于通用诊断，`01xx` 用于词法和语法，`02xx` 用于声明和名称解析，`03xx` 用于类型和签名，`04xx` 用于所有权和借用，`05xx` 用于属性和语义事实。

终端默认按严重度着色。重定向、非空 `NO_COLOR` 和 `TERM=dumb` 下默认输出纯文本。单文件编译可用 `--color=auto|always|never` 覆盖，`VYX_COLOR` 可为整个项目及其编译子进程设置相同选项。`language.diagnostics` 验收两代编译器的定位、建议、颜色和退出状态。

## 当前语法

函数、顶层整数常量、局部 `let` 与 `var`、递归、前向调用、算术与比较、`if/else`、`while` 和提前返回构成自举子集。函数参数和结果显式标注类型，局部绑定可从初值推导。条件要求 `bool`，调用实参从左到右求值。可变局部在函数入口分配栈槽，在声明处初始化。

有返回值的函数、方法和闭包可以用末尾表达式交付结果。例如 `fn add(a: i32, b: i32) -> i32 { a + b; }` 返回两数之和，末尾分号可省略。末尾的嵌套块和条件分支沿用这一规则，每条可达的退出路径都需要给出结果。显式 `return value;` 可在前面提前退出。编译期调用和原生调用遵循相同的类型、移动、借用及清理规则。用 `tests/implicit_returns.vyx` 验收。

`t.func(x)` 在没有同名实例方法或可调用字段时调用当前作用域可见的自由函数。首参为 `T` 时按值复制或移动，为 `&T` 或 `&mut T` 时按实例方法的接收者规则自动借用。独占借用需要可变绑定、独占引用、可独占访问的投影或当前表达式内的临时接收者。返回值借自接收者时，按首参的借用契约检查寿命。`tests/ufcs_borrows.vyx` 和 `tests/check_modules.cmake` 覆盖原生、编译期与模块分离编译。

`value |> f(x) |> g()` 依次调用 `f(value, x)` 和 `g`，每个实参只求值一次。管道优先级低于 `||`，可用括号把管道结果交给外层运算。两种调用都支持声明别名、泛型、重载和命名实参。管道阶段也可使用模块限定的自由函数或运行期的具名函数值。用 `tests/pipeline.vyx` 验收管道和成员调用优先级。

编译器使用 `i32`、`bool`、UTF-8 借用 `&str`、拥有型 `String` 和 `rawptr`。入口支持 `fn main() -> i32` 和 `fn main(argc: i32, argv: rawptr) -> i32`。原生函数集中在命名 ABI 块中，每个函数签名以分号结尾。例如

```vyx
extern "C" {
    fn putchar(c: i32) -> i32;
    fn abs(value: i32) -> i32;
}
```

共享记录使用 @[repr(C)]，成员依声明顺序布局。@[packed] 将成员对齐上限设为 1 字节，@[packed(N)] 设为 N，@[align(N)] 提高记录整体的最低对齐。N 为二的幂。压紧字段可以按值读写，形成类型化借用需要字段满足自然对齐。tests/abi.cpp 和 tests/abi.vyx 验收独立编译的布局、对齐和字段写回。

C 回调类型写作 `cfn(i32) -> i32`，存储大小和对齐与目标平台指针一致。具名函数可按期望签名绑定为回调，C 函数可接受和返回回调。复制该值只复制代码地址。回调参数和结果支持整数、浮点数、原生指针和 C 回调，返回类型也可为 `void`。带捕获的闭包需要环境，使用 Vyx 的 `fn` 类型。

在 x86-64 和 AArch64 的 `extern "C"`、`export "C"` 和 `cfn` 顶层参数与返回位置，`vector<f64,2>` 和 `vector<f32,4>` 对应 C 的 128 位浮点向量。普通 Vyx 存储仍是连续数组。C 端可用 Clang 的 `__attribute__((vector_size(16)))` 声明类型。Win64 x86-64 入参通过对齐到 16 字节的地址传递，返回值走向量寄存器。用 `tests/c_simd.c` 与 `tests/c_simd.vyx` 验收。

`cfn(Pair) -> Pair` 可按值接收和返回 `@[repr(C)]` 结构体，使用与 C 导入、导出相同的布局和字段规则。含按值结构体的回调签名也可使用对应 C `_Bool` 的 `bool`。绑定 `extern "C"` 函数取得原始 C 地址。绑定具名 Vyx 函数生成目标 C ABI 入口，同一编译单元中的绑定复用该入口。用 `tests/c_callbacks.c` 与 `tests/c_callbacks.vyx` 链接验证两个方向。

传给 `cfn` 形参、赋给带 `cfn` 类型的绑定或从 `cfn` 返回位置交付时，可直接使用无捕获闭包。例如 `apply([](pair) { pair })` 的形参和返回类型由 `apply` 的 `cfn(Pair) -> Pair` 形参确定。编译器生成无环境的目标 C ABI 入口，C 可以保存该地址供后续调用。用 `tests/c_callbacks.c` 验收独立 C 对象调用闭包和保留回调地址。

泛型函数可接收 `cfn(T) -> R` 回调，单态化后按具体的参数和返回类型校验 C ABI。重载解析接受具名函数和无捕获的 lambda，包括参数类型已写全和零参数的写法。已存为 Vyx `fn` 的函数值不能隐式转为 `cfn`。用 `tests/c_callbacks.vyx` 验收推导所得的结构体回调在 Vyx 和 C 两端的按值调用。

`c_callback::<cfn(Pair, rawptr) -> Pair>([owner](p) { ... })` 移入闭包，返回 `(entry, userdata, release)`，其中 `release` 的类型是 `cfn(rawptr) -> void`。默认最后一个形参接收 `userdata`，可在类型实参后用从零开始的常量索引选择其他 `rawptr` 形参。其余形参和返回类型用于推导闭包签名。闭包可以拥有捕获，借用捕获须有静态寿命。C 持有这组地址期间须串行调用，注销回调并等最后一次调用结束后对 `userdata` 调用一次 `release`。注册失败时由注册方释放。释放会析构闭包和其拥有的捕获。用 `tests/c_userdata.c` 验证跨调用栈保存、重复调用、取消及析构。

外部函数可使用整型、浮点和原生指针参数或结果，也支持 `void` 结果和调用期间有效的 `&str` 参数。本机目标的指针宽度决定 `usize` 和 `isize` 的 MLIR 位宽。当前 Vyx 字符串引用指向一个包含四字节本机长度和随后 UTF-8 字节的对象。C 函数读取时须遵循此布局和借用期。这是 Vyx 自身的 ABI。

## 类型化序列化

项目依赖 `std:serde` 后可用 `use std.serde;` 导入 `Serialize` 和 `Deserialize`。用 `#[derive(Serialize, Deserialize)]` 或 `derive(Serialize, Deserialize)` 为结构体和枚举生成实现。字段类型需实现对应 trait。SDK 已提供布尔、整数（含 `i128`/`u128`）、浮点数、Unicode 字符、`String`、`Vec<T>`、`Option<T>`、定长数组、一元到八元组、`Value`、`TemporalValue` 以及配合 `std:collections` 使用的 `Dict`、`BTreeMap`、`Set`、`BTreeSet` 的实现。自定义类型也可以手写 trait 实现。

`json_to_string(&value)` 和 `toml_to_string(&value)` 返回 `Result<String, SerdeError>`。用 `json_from_str::<T>(text)` 或 `toml_from_str::<T>(text)` 直接得到拥有型的 `T`。结构体按字段名读写，读取时允许额外字段，缺少必填字段报 `MissingField`。缺少 `Option` 字段或显式传入 JSON `null` 得到 `None`。

枚举用只有一个键的对象保存变体名。单元变体的值是空对象，位置载荷是数组，具名载荷是对象。例如 `{"Idle":{}}`、`{"Pair":[1,2]}` 和 `{"Move":{"x":1}}`。两种格式都用 `{"None":{}}` 和 `{"Some":值}` 区分选项，因此嵌套选项可完整往返。TOML 顶层须为表。用 `tests/stdlib_serde_derive.vyx` 和 `build.stdlib` 验证手写输入、跨格式往返、跨模块派生及错误分类。

定长数组和元组按数组保存，元组样式同样用于枚举位置载荷，长度不符报 `TypeMismatch`。映射保存为对象，键通过 `SerdeKey` 转为文本，内置支持 `String`、`char`、`bool` 和各整数类型，自定义键可实现 `SerdeKey`；解码校验键的范围和规范化后的重复键。集合保存为数组。超出 `i64` 或 `u64` 的 128 位整数编码为规范十进制文本，范围内编码为数值，解码两者都接受。`Value` 递归复制自身；`TemporalValue` 在 TOML 中往返，JSON 编码保持 `UnsupportedValue`。`&str` 和 `&mut str` 字段支持派生 `Serialize`，派生 `Deserialize` 会提示改用 `String` 或手写实现。裸指针、`cfn` 和 `fn` 闭包没有可移植表示，不实现序列化 trait 并在派生时报告诊断。

`@[serde(rename = "wire_name")]` 更改具名字段或枚举变体在两种格式中的名称。`@[serde(default)]` 在缺少字段时调用 `std.serde.Default::default()`，`@[serde(default = expression)]` 使用声明作用域内的 Vyx 表达式。`skip` 省略输出并忽略输入中的字段，反序列化时用显式默认表达式或字段类型的 `Default` 初始化。位置载荷的跳过字段不占数组位置，末尾带默认值的字段允许省略。多项配置用逗号分隔，也接受 `#[serde(...)]`。

## 原生异步任务

项目在 `[dependencies]` 中声明 `scheduler = "std:tasks"`，在目标的 `deps` 中加入 `"scheduler"`，源码导入 `use std.tasks;`。`async fn f(...) -> T` 在调用时排入当前线程的就绪队列，并交付拥有型 `Task<T>`。普通入口和异步任务都可用 `await f(...)` 取得结果。无返回值的任务交付空元组。丢弃任务句柄会等待任务结束并清理结果，因此其析构也可能运行其他已就绪任务。

Vyx 调度器维护就绪队列、等待者和定时器。Windows 直接调用 Fiber API，Linux 直接调用 `ucontext` 和 `mmap`，目标头文件提供 ABI 大小和偏移。挂起时任务保留局部对象与其借用。传入新任务的拥有型参数按值移动，借用参数须有静态寿命。普通 `async fn` 及其句柄留在创建线程。外部阻塞调用会占用该线程。`yieldNow()` 和 `await delay(0)` 主动让出执行。`delay(ms)` 在句柄中保存单调时钟截止时间，等待时挂起调用者。`prioritize()` 可提升本地任务优先级，普通队列就绪时最多连续调度八个优先任务。

Windows、Linux、macOS 和 FreeBSD 默认的 `std:tasks` 项目接入 Vyx 原生有界工作窃取线程池。选择 `target = "portable"` 可以在这些平台及 Android 上使用相同的并行任务 API，无需部署并行共享库；只在需要增加调度线程时通过平台启动线程，队列、并发上限和协程唤醒仍由 Vyx 管理。用 `tests/portable_tasks.py` 验收。`parallel async fn`、`spawn_parallel(work)`、`spawn_parallel_void(work)` 使用默认线程池，返回 `Task<T>`。通过 `try_transfer()` 取出可跨线程等待的 `RemoteTask<T>`，到达接收线程后用 `into_task()` 取回句柄。也可用 `TaskPool::new(n)` 限制工作线程数，调用 `pool.spawn(work)` 或 `pool.spawn_void(work)`。任务开始后始终在同一工作线程恢复。等待期间可调度尚未开始的工作，即使单线程池里的生产者后提交也能唤醒先等待的消费者。销毁池后已有任务继续运行，默认丢弃任务句柄时仍会汇合并清理结果；无须等待结果的并行任务可显式调用 `detach()`，或用 `abort_and_detach()` 先请求取消再释放等待端。结果、取消字及捕获由工作端与等待端共享的生命周期管理，本地纤程和定时器不支持 detach。

```vyx
parallel async fn size(text: String) -> usize {
    await delay(1);
    return text.len();
}
fn main() -> i32 {
    let s = String::from("hello");
    let owned = spawn_parallel([s]() { s });
    let n = await size(await owned);
    return n as i32;
}
```

并行任务、线程和线程池入口接受 `fn_once<'static, Send>`，作业图使用 `fn<'static, Send>`。编译器检查捕获、并行参数及跨线程结果的 `Send` 约束。`Sync` 表示共享借用可跨线程使用。`Arc<T>`、`WeakArc<T>`、`RwLock<T>` 的载荷需要 `Send + Sync`，`Mutex<T>` 和通道的载荷需要 `Send`。`Rc`、`Weak`、本地 `Task` 与裸指针不会自动满足 `Send`。显式无栈 `spawn_stackless(initial, step)` 采用 `PollStep::Again(state)` 重新提交可迁移的状态，`Ready(value)` 完成；每步不得阻塞，普通 `async fn` 仍使用栈式协程。用 `tests/stdlib_stackless.vyx` 验收。

不透明类型只有定义模块可以显式实现这些标记；手工实现必须写明 `@[thread_contract("安全不变量")]`，契约随接口保存。编译器检查结构类型、边界和所有者，但不能证明外部 FFI 的内部同步、析构或线程亲和性。见 `compiler/traits/threading.vyx`、`tests/stdlib_thread_types.vyx`、`tests/stdlib_parallel_tasks.vyx` 和 `tests/stdlib.py`。

`promise::<T>()` 返回 `(Promise<T>, Future<T>)`。`Promise.clone()` 复制生产端，首个 `try_resolve(value)` 发布结果，其余交还原值。消费端只有一个，`await future` 在所有生产端放弃或等待任务取消时可返回 `None`。两端通过原子引用计数共享结果槽。

`Task.abort()` 可跳过未启动入口，运行中的任务通过 `cancelled()` 检查取消，定时器和 Future 等待可提前唤醒。可取消任务用 `wait_result()` 获取 `Result<T,TaskError>`。`wait_timeout(ms)`、`select` 和 `select_timeout` 保留句柄。`timeout(task, ms)` 到期时交还任务。`join_all` 和 `TaskGroup.wait()` 按提交顺序返回结果。任务组析构先请求取消所有子任务，再等待清理。用 `tests/stdlib_task_control.vyx` 验收。

工作入队或结果发布时，调度器递增通知序号。执行线程阻塞前会在锁内复核序号，防止错过已经到达的通知。Windows 使用 SRW 锁与条件变量，POSIX 使用 pthread 条件变量。挂起任务的栈和等待队列都由所属线程操作。用 `tests/async_runtime.c` 验收多等待者与定时器，用 `tests/stdlib_tasks.vyx`、`tests/stdlib_parallel_tasks.vyx` 和 `tests/stdlib.py` 验收跨线程唤醒、任务句柄转移、借用及析构。

Android 项目使用同一套 `std:tasks` 接口。本地 `async fn` 只依赖系统运行库。并行任务需要随应用打包相应 ABI 的 `libvyx_parallel.so`及其系统动态依赖。使用 SDK 发布这些库时，在项目目标添加 `libs = ["sdk:parallel"]`，并为相应架构配置 `parallel_runtime`。Android 按需加载并行后端，调用 `parallel_available()` 可先检查是否可用。缺少后端时可选择本地任务，直接提交并行任务会给出运行时诊断。

`runtime/android/context.S` 分别保存 arm64-v8a、armeabi-v7a、x86_64 和 x86 的 ABI 寄存器及浮点控制状态。栈使用设备实际页大小布置保护页，arm64 任务另有独立的影子调用栈。在 Android 主线程从同步代码等待任务期间，系统 Looper 需要等该调用返回才能继续分发消息。`build.android_async` 交叉构建本地和并行任务程序，Linux 的 `build.stdlib` 另外用实际的 Vyx 原生并行动态库执行相同的动态绑定。

将 `VYX_CLANG` 设为 NDK 自带的 `toolchains/llvm/prebuilt/<host>/bin/clang`（Windows 为 `clang.exe`），再运行 `vyxc build --triplet aarch64-linux-android24` 即可构建 ARM64、最低 API 24 的目标。项目构建会为可执行文件和共享库编译并链接同 ABI 的应用运行库，显式配置的 `platforms.<triplet>.runtime` 优先生效。运行 `python tests/android_async.py --compiler <vyxc> --ndk <NDK目录> --serial <adb设备号>` 可验证四个 ABI 的链接，并在指定设备上执行它支持的 ABI。

## SDK 并行作业

项目在 `[dependencies]` 声明 `parallel = "std:sync"`，把 `"parallel"` 加入目标的 `deps`，源码导入 `use std.sync;`。

```vyx
use std.sync;

fn run_pair(first: fn<'static>() -> void, second: fn<'static>() -> void) -> Result<(), JobError> {
    var graph = JobGraph::new();
    let a = graph.add(first);
    let b = graph.add(second);
    graph.depends_on(b, a);
    let running = graph.submit(2)?;
    return running.wait();
}
```

`submit(workers)` 消费作业图并提交给 Vyx 原生工作窃取池，`workers` 限制单图同时执行的作业数。`run(workers)` 提交并等待结果。后继在所有前置作业成功后才能启动。环、重复依赖、跨图令牌和无效并发数在执行前报告。用 `add_fallible` 添加返回 `Result<(), i32>` 的作业。首个报告失败的作业及其原始错误码经 `JobError::Failed` 返回，尚未开始的工作可被取消。

`JobGraph.add_value()` 和 `then()` 通过 `JobOutput<T>` 发布和借用前驱结果。`JobRun.wait()` 消费句柄。`JobRun` 和 `JoinHandle` 可用 `ready()` 和 `wait_timeout(ms)` 检查完成状态，`abort()` 可取消尚未开始的工作。句柄提前析构时也会等待作业图完成，然后在释放句柄的线程清理所有捕获，包括跳过的作业。作业接受拥有型捕获和静态借用。共享可变状态须通过依赖关系或同步原语隔离访问，线程绑定的 `std.tasks` 句柄须在创建线程使用。

项目构建将目标 ABI 的并行运行库与配套依赖放到应用产物目录。交叉构建可从 SDK 的 `lib/<triplet>` 查找目标库，或用 `platforms.<triplet>.parallel_runtime` 指定目标安装前缀。用目标工具链配置 `runtime/parallel` 的独立 CMake 项目即可生成该前缀。用 `parallel.dag` 和 `build.stdlib` 验证并发上限、执行顺序、取消、析构和 SDK 链接。裸 wasm32 显式使用 `std:sync` 的 `serial_jobs`，同步按拓扑顺序执行，无宿主导入和操作系统线程；运行 `build.web.serial_jobs` 验收。

### 线程、线程池与同步

`spawn([capture]() { ... })` 启动独立的原生线程，入口在独立操作系统线程中执行。`ThreadPool::new(n)` 创建并发上限为 `n` 的 原生工作窃取池，`submit()` 可在其中排队多项工作。两者交付同一种 `JoinHandle<T>`。`join()` 消费句柄并返回结果，提前析构句柄同样会等待。工作返回后在线程内析构闭包捕获，尚存的作业句柄持有其线程池资源，提交端可先析构。`spawn_void()` 和 `submit_void()` 接受 `void` 工作，汇合结果为空元组。跨线程闭包使用拥有型捕获或静态借用。线程绑定的资源仍须留在所属线程。

`Arc<T>` 通过原子引用计数共享所有权。`clone()` 创建另一个强引用，`get()` 交付共享借用。`*arc` 可读取 `i32` 等可复制的载荷。`downgrade()` 交付可克隆的 `WeakArc<T>`。`upgrade()` 在强引用存续时原子地取得 `Some(Arc<T>)`，强引用计数归零后返回 `None`，包括载荷析构尚未结束的期间。使强引用归零的线程负责析构载荷，控制块在强弱引用均释放后回收。用 `tests/stdlib_sync.vyx` 验收多线程升级与释放的竞争。

`Mutex.lock()`、`RwLock.read()` 和 `RwLock.write()` 交还持有锁的守卫，离开作用域时自动解锁。`std:sync` 的锁、条件变量、通道、屏障、信号量及汇合在协程内等待时挂起当前任务。目标只使用 `std:sync` 的 `portable` 和 `std:tasks` 的 `local` 时无需为目标部署并行共享库。用 `tests/stdlib_cooperative.vyx` 和 `tests/stdlib_local_sync.vyx` 验收。

`Mutex<T>::with_lock()` 在回调内独占访问载荷。`RwLock<T>::with_read()` 与 `with_write()` 分别提供共享和独占访问。对应的 `try_` 方法在无法获取锁时返回 `None`。编译器检查受锁保护的借用在回调结束前归还。`Condvar::wait_until(mutex, predicate, work)` 持锁检查条件，在等待期间释放锁，在条件成立后持锁执行 `work`。更新共享条件后可调用 `notify_one()` 或 `notify_all()`。`Barrier::wait()` 可重复使用，每轮恰有一个调用者获得 `true`。`Semaphore::acquire()` 和 `try_acquire()` 获得拥有型许可，许可析构归还名额。原子布尔、32 位和 64 位有符号及无符号整数、指针宽整数和 `AtomicPtr<T>` 支持指定 `MemoryOrder`，默认 `SeqCst`。整数支持回绕加减。`fence()` 提供线程间栅栏。底层 `ptr_atomic_*` 接受字面量 `"relaxed"`、`"acquire"`、`"release"`、`"acq_rel"`、`"seq_cst"`，在发射 MIR 前拒绝不合法的组合。用 `tests/stdlib_orders.vyx`、`driver.pipeline` 和 `tests/check.cmake` 验收。

`channel::<T>()` 创建无界队列，`bounded_channel::<T>(capacity)` 创建有界队列并要求正容量。`Sender<T>` 和 `Receiver<T>` 均可克隆，多个生产者和消费者共享同一 FIFO。`send()` 与 `recv()` 可阻塞，`try_send()` 和 `try_recv()` 会报告满、空或关闭。发送失败交还未发送的值。最后一个发送端释放或显式 `close()` 后，接收端可以读完已排队的值。最后一个接收端释放时会唤醒等待发送的线程，并在释放队列锁后析构剩余值。线程池的阻塞操作需要空余工作线程推进，独立线程适合互相等待的生产者与消费者。`tests/stdlib_sync.vyx` 和 `build.stdlib` 验收多线程争用、释放、闭包寿命与分离链接。

## 程序参数与输出

进入 Vyx 的 `main` 后，任一函数可调用 `getArgs() -> (i32, **u8)`。元组的 `.0` 是含程序名的参数数量，`.1` 指向宿主提供的参数表。每个参数以零字节结尾，最后一个参数之后还有一个空指针。程序可在运行期间读取这块存储，释放由宿主管理。静态初始化器运行时入口尚未接收参数。

应用可通过 `std:args` 包的 `Args` 静态接口读取共享的 UTF-8 参数和解析选项，见下文「SDK 命令行参数」。

`print(text)` 接受 UTF-8 字面量、字符串视图和 `String`，按长度写入标准输出，保留内嵌零字节。需要换行时在文本中写 `\n`。原生测试位于 `tests/console.py` 和 `tests/check_process_args.cmake`。

`runtime/console.vyx` 实现输出，`runtime/streams.vyx` 通过目标 C ABI 获取标准流，`runtime/panic.vyx` 提供诊断和闭包内存管理。当前两代编译器共用由母本编译的 Vyx 运行库。发布版编译器由 Stage 2 生成。`runtime/host/` 直接绑定系统文件、进程、文件锁和动态加载接口，用 `Buffers` 分块读写字节。宿主头文件提供结构偏移与标志值，供构建期生成 Vyx 常量。

## 可选值与类型化错误

内建泛型枚举 `Option<T>` 有 `Some(T)` 和 `None` 两个变体；`Result<T, E>` 有 `Ok(T)` 和 `Err(E)` 两个变体。构造、模式匹配、借用约束和活动载荷析构沿用枚举规则。有确定返回类型或绑定类型时可以省略变体的枚举前缀。

`expr?` 和 `try expr` 对操作数求值一次，成功时移出载荷，失败时从当前函数返回 `None` 或携带原错误的 `Err`。所在函数须返回同一类枚举，传播 `Result` 时错误类型也须一致。成功类型可以改变。`fail error;` 在返回 `Result` 的函数中直接返回错误，`return fail error;` 也可构造错误分支。用 `tests/propagation.vyx` 验证失败路径上已求值实参、未完成聚合和外层局部的析构顺序。

## 所有权和字符串

`str` 是不定长 UTF-8 文本，函数参数和局部视图写作 `&str` 或 `&mut str`。字面量的共享视图具有静态寿命。`String::from(view)` 和 `owner.clone()` 创建独立拥有的副本；绑定、传参、返回会转移拥有者。覆盖、离开作用域及提前返回会释放仍拥有的文本。标量及共享引用按值复制，独占引用可移动，并可在不返回引用的调用中临时再借用。向多个分支传递所有者后，使用前须保证每条可达路径都有值。

`&owner` 和 `owner.as_str()` 产生共享视图；`&mut owner` 和 `owner.as_mut_str()` 要求可变绑定。`str_len` 返回字节长度，`str_byte` 检查范围并读取字节，`str_make_ascii_uppercase` 通过独占借用修改 ASCII 字母，同时保持 UTF-8 有效性。对标量可使用 `&T`、`&mut T`，并通过 `*r` 读写。借自局部存储的视图不能从函数返回。循环回边要求外部绑定的所有权状态一致。

函数可在签名中声明借用结果的来源。例如 `fn first<'a, 'b>(x: &'a str, y: &'b str) -> &'a str` 允许调用方在 `y` 的所有者释放后继续使用结果。多个输入共享返回寿命时，调用方按所有可能来源检查。输入寿命唯一时可省略标注。多个来源无法消歧时须显式标注。共享的 `&'static str` 可以接受字面量。

带借用字段的记录可通过可变形参更新。例如 `fn install<'a>(dst: &mut View<'a>, src: &'a str) -> void` 将 `src` 的寿命与可写入的字段关联。直接、递归、函数值和动态派发调用都按声明检查可能写入的来源。可能写回的独占引用按移动传参。调用之后按所有可能来源检查目标的读取、再次借用和析构。对应实现和用例位于 `compiler/ownership/writebacks.vyx` 与 `tests/writebacks.vyx`。
可变记录实参的字段按形参声明的寿命合并可能来源。两个不同寿命的字段经调用后仍可分别返回。把两个独立的可写寿命转交给要求二者相同的形参会报错。投影或擦除后的别名缺少确切目标时，检查覆盖所有可能的目标。清理点还会检查仍存活的析构钩子所读取的借用，确保相应所有者届时仍然有效。


## 函数泛型与单态化

`fn identity<T>(value: T) -> T { return value; }` 可以通过 `identity(42)` 或 `identity::<i32>(42)` 调用。类型参数支持出现在参数、结果、局部声明和泛型调用中。编译器可以从实参以及直接调用所在的绑定、返回或形参类型推导实参，也可以组合类型参数和生命周期参数。

新增语言特性时，先验证具体类型的所有权和析构，再验证同一操作的泛型实例。每组实际调用的类型实参生成一个 MLIR 函数，递归调用和重复调用复用实例。实例函数体沿用普通函数的类型、移动、借用及析构检查。例如 `identity(n)` 复制 `i32`，而 `identity(owner)` 转移 `String`。自由函数、记录和方法支持类型参数。泛型函数体在实例化时检查。

常量参数可用于记录、枚举、函数和方法。例如 `Block<T, const N: usize>` 的字段可写成 `[T; N + 1]`。函数调用可从数组实参推导单个未知长度；多个未知数需要其他形参、返回上下文或显式实参确定。`tests/const_parameters.vyx` 和 `tests/abi.cpp` 分别验收实例化与跨语言链接。

## 记录、方法与协议

`struct Pair<T> { left: T, right: T }` 声明带命名字段的独立类型。构造表达式必须给出全部字段，字段按书写顺序求值，布局按声明顺序排列。空记录占一个字节。含拥有型字段的记录支持部分移动，作用域结束时释放剩余字段。

`impl` 块可定义关联函数和方法。裸 `self` 按值接收实例，遵循普通参数的复制与移动规则。`&self` 共享借用，`&mut self` 独占借用。

```vyx
struct Counter { value: i32 }
trait Measure { fn measure(&self) -> i32; }
impl Measure for Counter {
    fn measure(&self) -> i32 { return self.value; }
}
fn read<T>(x: T) -> i32 where T: Measure { return x.measure(); }
```

`interface` 也声明静态协议。协议支持默认方法、关联类型和关联常量。泛型约束统一写在 `where` 子句中，如 `where K: Key + Hash, V: Encode`。修改这些规则时，用两代编译器运行 records、record_fields、methods、traits 和 bounds 用例，并运行 Itanium ABI 跨语言链接测试。

`trait Child: Parent + Other { ... }` 和 `interface Child: Parent + Other { ... }` 声明父协议。具体类型通过单独的 `impl` 满足各父协议，泛型实现实例化时检查该约束。`where T: Child` 可使用传递继承的方法与关联项。菱形继承共享同一声明，无法消歧的同名成员会报错。满足动态派发要求时，`&dyn Child` 可直接调用继承方法，也可转换为 `&dyn Parent`。独占借用可以保留独占权限或降为共享，权限不能反向提升。用 `tests/supertraits.vyx` 和 `tests/check_modules.cmake` 验收。

`struct Vec<T>` 和 `struct Dict<K, V> where K: Key` 分别声明一个和两个独立类型参数。方法、函数和记录可在参数列表末尾声明一个类型包，如 `Ts...`。调用点可显式指定元素类型，也可从实参推导。包保留类型和顺序，允许零个元素。`where Ts: Key` 逐个检查包中的类型。

```vyx
fn sum<Ts...>(xs: Ts...) -> i32 { return (0 + ... + xs); }
fn forward<Ts...>(xs: Ts...) -> i32 { return sum::<Ts...>(xs...); }
```

值参数包可以用 `xs[0]` 等常量下标选取单个参数。下标从零开始，越界在实例化时诊断。每个位置保留实际类型和普通参数的复制、移动与借用规则。`xs.len()` 返回编译期已知的 `usize`，空包长度为零。`for item in xs` 按顺序为每个元素展开循环体，`item` 每次使用对应参数的具体类型。循环入口按值接收参数包，提前退出时析构尚未迭代的拥有型值。用 `tests/pack_access.vyx` 验收原生与编译期行为。

类型包支持同样的常量下标。`fn first<Ts...>(xs: Ts...) -> Ts[0] { return xs[0]; }` 在实例化时选择返回类型并检查下标。类型下标也可使用整数常量参数，例如 `Ts[N + 1]`。返回借用沿用所选参数的来源。依赖类型下标的 Itanium 符号以 `Dy` 编码类型包和下标表达式。用 `tests/pack_types.vyx` 验收。

`&dyn Measure` 和 `&mut dyn Measure` 是借用的协议对象，分别持有数据地址和实现表地址。对同一个形参调用方法时，运行期根据传入的实现表选择目标。接收者的可变性和返回借用的寿命仍由编译器检查。用于动态派发的方法须有借用接收者，并且擦除实现类型后仍有确定的签名。实现位于 `compiler/traits/dynamic.vyx`，参数包处理位于 `compiler/generics/packs.vyx`。使用 `tests/dynamic.vyx`、`tests/packs.vyx` 和 `tests/type_generics.vyx` 验收。

底层改动须用普通 Vyx 客户代码验证。`tests/container_foundation.vyx` 用 `Vec<T>` 搬迁已初始化元素，用 `Dict<K, V>` 处理哈希碰撞、重建桶以及替换拥有型值。`tests/destructors.vyx` 按运行时计数检查提前返回、部分移动、覆盖、数组与堆对象的析构。原生执行应返回 42。

`impl T` 中的 `fn drop(&mut self) -> void` 使记录按所有权移动。编译器先调用钩子，再按声明逆序清理字段；钩子负责释放字段以外由该类型管理的资源。使用裸存储的容器须维护容量和已初始化区间。`ptr_offset` 以元素为单位寻址，`ptr_read` 从已初始化位置移出，`ptr_write` 初始化空位。这三项操作的边界、对齐和槽位状态由容器实现保证。

`derive(Clone, Eq, Hashable)` 写在类型声明前。可派生的协议还包括 `Copy`、`Ord`、`Debug` 和 `Display`。派生方法使用同一套 trait 调用和 `where` 检查，按具体泛型实例判定字段资格，枚举操作只访问活动载荷。重载解析结合接收者、实参类型及约束；记录可用 `add`、`eq`、`index` 等方法定义运算符。`tests/derive.vyx` 和 `tests/overloads.vyx` 覆盖这些组合。

顶层、`class`、`struct` 和固有 `impl` 可声明 `static let`、`static var`。关联静态成员用 `类型::名称` 访问，遵循模块可见性。泛型类型按具体类型实参持有各自的存储。关联静态成员独立于实例布局和构造。静态拥有者在替换时清理旧值，程序退出时按初始化逆序清理剩余值。`tests/statics.vyx` 和 `tests/check_public_contracts.cmake` 验收静态存储、布局、析构顺序和分离链接。`tests/temporary_drops.vyx` 检查方法临时接收者在完整表达式结束时的清理，`tests/branch_views.vyx` 检查控制流汇合时各字段的借用来源。

函数体内也可使用 `static let`、`static var`，例如 `static var calls = 0;`。名称遵循声明处的块作用域。执行首次到达声明时才计算初值，可以使用当次调用的形参和局部值。泛型函数按单态实例共享相同声明的存储。并发进入时等待当前初始化完成，协程等待时让出执行。初始化通过 `?` 或异常提前离开后，下一次到达可以重试。初始化期间递归进入同一声明会报告错误。静态存储只保留静态借用，成功初始化的拥有型值参与退出时析构。对已初始化的可变值进行跨线程读写时，使用同步原语。用 `tests/local_statics.vyx`、`tests/local_statics_threads.c` 和 `tests/stdlib_tasks.vyx` 验收。

裸 Wasm 的非共享内存模块将局部静态量与初始化守卫保存在模块实例中。`?` 传播失败时复位守卫，初始化期间递归进入时触发 Wasm 陷阱。`build.web.local_statics` 用 Node 执行 O0 和 O2 模块，验证首次初始化、值复用、失败后重试和递归诊断。

共享内存的裸 Wasm 用原子守卫发布局部静态量，实例私有的标记识别递归初始化。项目的 `link_args` 含 `--shared-memory` 时，Vyx 与原生对象均以原子操作和批量内存特性编译。配合 `--import-memory`，每个 Worker 实例化同一个模块并导入同一块 `WebAssembly.Memory`，宿主为每个实例配置独立的线性内存栈。Worker 等待同一次初始化，成功或经 `?` 失败都会唤醒等待者。`build.web.shared_statics` 用多个 Node Worker 验证值发布、复用和跨 Worker 重试。

## 运算符重载

内建二元 `+`、`-`、`*`、`/`、`%` 可自动读取任一侧的整数或浮点共享引用。操作数从左到右各求值一次，读取后按原有数值类型规则计算。算术复合赋值也可读取右侧的共享引用，例如 `n += &m`。用 `tests/borrowed_arithmetic.vyx` 验收原生与编译期执行。

在记录的 `impl` 或其 trait 实现中声明下列方法。算术和位运算的右操作数及结果类型由方法签名决定。右形参为 `&T` 时，运算符可以对 `T` 操作数自动取共享借用。普通比较方法返回 `bool`。

| 表达式 | 方法（按符号顺序） |
| --- | --- |
| `a + b`、`a - b`、`a * b`、`a / b`、`a % b` | `add`、`sub`、`mul`、`div`、`rem` |
| `+a`、`-a`、`!a`、`~a` | `pos`、`neg`、`not`、`bitnot`，仅接收 `self` |
| `a & b`、`a \| b`、`a ^ b`、`a << b`、`a >> b` | `bitand`、`bitor`、`bitxor`、`shl`、`shr` |
| `==`、`!=`、`<`、`<=`、`>`、`>=` | `eq`、`ne`、`lt`、`le`、`gt`、`ge` |
| `a = b` | `assign(&mut self, rhs: R) -> void` |
| 算术或位运算的复合赋值 | 对应方法名加 `_assign`，如 `shl_assign(&mut self, rhs: R) -> void` |
| `*a` 读、写 | `deref` 返回引用，`deref_mut` 返回独占引用 |
| `a[i]`、`a(args)` | `index`、`index_mut`、`call` |

声明初始化和重新初始化已经移出的绑定使用普通所有权转移。已初始化的记录可以通过 `assign` 自定义覆盖操作。复合赋值只求值一次左侧位置和右操作数。内建整数移位将位移量按左操作数位宽取模，有符号数右移补符号位。

显式比较运算符方法优先。缺少 `ne` 时，`a != b` 对 `a.eq(b)` 的布尔结果取反。没有相应的排序方法或 `Ord::cmp` 回退时，若接收者与形参使用同一值类型或同一共享引用类型，`a > b` 可以调用 `b.lt(a)`，`<` 与 `>`、`<=` 与 `>=` 均可这样反向调用。操作数依旧先左后右各求值一次。用 `tests/operator_comparison.vyx` 验收原生与编译期行为。

## 自动派生

支持 `#[derive(Debug, Clone, Copy)]` 属性形式，也可以在顶层的记录、类或枚举前写 `derive(Clone, Copy, Eq, Ord, Hashable, Debug, Display)`，可按需选择其中几项。方法分别为 `clone() -> Self`、`eq(other: &Self) -> bool`、`cmp(other: &Self) -> i32`、`hash() -> u64`、`debug() -> String` 和 `display() -> String`，均共享借用接收者。标记协议 `Copy` 按具体字段、独占借用与析构责任判定，泛型实例逐个检查。浮点字段支持克隆与格式化，含浮点的类型需要显式定义相等、全序及哈希策略。

实现位于 `compiler/traits/derive/derive.vyx`、`compiler/traits/derive/derive_values.vyx` 和 `compiler/traits/derive/derive_operators.vyx`。按声明顺序处理记录字段及组合基类，枚举先比较变体，再处理活动载荷。字段上的显式 trait 实现参与外层派生；自定义析构的类型可自行实现 `Clone`。六种比较运算可共享借用两个操作数，`Ord::cmp` 的负值、零与正值分别表示小于、等于和大于。插值可通过 `Display` 格式化具名记录。原生验收使用 `tests/derive.vyx`。

## 条件、匹配与编译期执行

语句支持 `if (cond) { ... } elif (cond) { ... } else { ... }`。条件表达式的每个分支产生同一类型的值，必须提供最终的 `else`。`&&` 和 `||` 按需从左向右求值，`&&` 优先级较高。匹配支持 `case let x` 整值绑定、`case _` 通配、枚举载荷解构和 `if` 守卫。守卫成功后才转移载荷。

`comptime { ... }` 支持标量、静态 UTF-8 文本借用以及嵌套的数组和元组，可作为局部绑定、函数实参和返回值。`str_len` 和 `str_byte` 可在编译期读取文本字节。数组支持索引与按值 `for in`，元组支持投影与解包。可变绑定按值更新聚合成员。条件、`while`、计数式 `for`、带标签的 `break` 和 `continue` 沿用运行期控制流语义。具有 Vyx 函数体的自由函数支持重载、显式或推导的泛型、约束、参数包以及命名和默认实参。支持递归，求值有步数和调用深度上限。顶层常量和 `static_assert` 使用同一求值器，包括 `sizeof::<T>()` 等布局查询。编译期可以构造记录和枚举，在泛型接收者上调用带独立类型参数和 `where` 约束的方法，并将修改写回可变局部或其投影。自定义序列可通过 `iter()` 和 `next()` 迭代，显式 `Iterator` 实现按协议选择 `next()`。专项用例见 `tests/comptime_calls.vyx` 和 `tests/comptime_iterator.vyx`。外部 C 函数需要在运行期调用。用 `tests/comptime_values.vyx`、`tests/comptime_loops.vyx` 和 `tests/control_composition.vyx` 对照编译期结果与原生执行。

编译期的局部和聚合投影可通过 `&T`、`&mut T` 跨函数借用，独占引用支持移动及调用期间的再借用。`for (_, item) in &mut pairs` 将每次写入落到原数组。解释器检查重叠借用、已移动值、返回和写回的借用来源，以及析构时仍会读取的来源。解释器内部的存储地址不可写入原生产物。

编译期的 `&dyn Trait` 和 `&mut dyn Trait` 依据实际输入选择相应实现，支持默认方法、泛型实现、返回借用和迭代。`String` 和带 `drop` 的记录可作为局部值使用。覆盖、提前返回、部分移动、迭代提前退出与临时接收者清理均依照剩余所有权执行。专项验收见 `tests/comptime_loans.vyx`、`tests/comptime_dynamic.vyx`、`tests/comptime_resources.vyx`、`tests/comptime_text.vyx` 及三者组合的 `tests/comptime_ownership.vyx`。

## 循环与迭代

`for (var i = 0; i < n; i = i + 1) { ... }` 在正常完成循环体和 `continue` 后执行更新表达式。三个子句均可省略。循环标签支持 `outer: while (...)`、`break outer;` 和 `continue outer;`，也可把标签写成 `'outer`。跳转按逆序清理途中退出的作用域，包含 `defer` 及已经初始化的拥有者。

`for value in sequence { ... }` 对序列求值一次。按值迭代数组依次移出元素，中途退出时释放余下元素；对 `&array` 与 `&mut array` 迭代分别取得共享和独占元素引用。自定义序列的无参 `iter()` 返回迭代器，也可直接传入迭代器。循环反复调用 `next()`，用枚举 `Some(item)` 取得元素，`None` 结束。固有方法、带 `where` 的协议实现及动态协议调用沿用普通方法的借用规则。用 `tests/loops.vyx` 和 `tests/check.cmake` 验收。

局部绑定和循环共享元组模式。用 `let (argc, argv) = getArgs();` 从一次调用中取出两个值；`var (x, y): (i32, i32) = point;` 同时声明两个可变局部。支持嵌套、空元组、单元素元组 `(x,)` 和忽略位 `_`。解包拥有型元组时按字段转移所有权，忽略的拥有型字段照常析构。解包借用的元组时按来源产生共享或独占借用，例如 `for (_, value) in &mut pairs { *value = 0; }`。

内建协议 `Iterator` 声明关联类型 `Item` 和方法 `fn next(&mut self) -> Option<Self::Item>`。容器可用 `iter()` 返回游标；游标可直接供 `for in` 消费。实现 `Iterator` 的游标按协议推进，即使它还声明了同名固有方法。泛型算法写作 `where I: Iterator`，元素类型写作 `I::Item`。当 `Item` 是键值元组时，可直接写 `for (key, value) in container`。验收见 `tests/tuple_bindings.vyx` 和 `tests/check_iterator_interface.cmake`。

## Effect 与字段迁移

`--emit=effects` 的 v2 清单以 `T` 行给出目标三元组、Itanium 编码、指针位宽和异常 ABI。每条声明事实的 `F` 行附带提供模块的逻辑身份。已标注属性的泛型记录、枚举、类、函数或方法实例化后，`I` 行把声明和属性关联到具体的 Itanium 类型编码或函数符号。消费模块可通过生产端的 `.vyi` 实例化并查询这些关系。

函数、方法和字段可以标记 `@[discard(logLevel=warning, "请改用新接口")]`。编译器在调用、取得函数值或访问字段的位置报告所选声明的说明。未使用的标记保持静默；构建可执行文件时，未引用且没有保留要求的标记函数可提前裁枝。可用级别为 `info`、`warning`、`error`，默认 `warning`，其中 `error` 中止编译。说明可省略，也可写作 `desc="..."`。生产端可发布标记接口，消费端经重载、泛型、别名或历史字段名使用时仍按声明的级别报告。专项用例见 `tests/discard.py`。

用 `--attr path/to/name.attr` 加载属性定义，可重复传入。CMake 的 `vyx_add_executable` 通过 `ATTRIBUTE_SCHEMAS` 将同一组定义提供给扫描、接口发布和对象编译。属性可继承参数、指定标量默认值和适用的声明种类。`consequence: record` 记录事实，`retain` 将声明加入保留集合，`reflect` 登记可查询的元数据。`vyxc source.vyx --emit=effects` 按稳定顺序输出事实。生产接口携带使用过的 schema 及其父项的签名，消费端加载定义时核对签名。

在 `@[version("3.0.0")] module geometry;` 中，字段 `@[migrate("1.0.0", "3.0.0", "x")] pub left: i32` 接受历史拼写 `x`。可叠加来自不同版本的多条迁移。每条关系都进入 Effect 清单。构造、投影、借用、写入与可见性检查复用当前字段的存储和权限。同一字段重复声明来源版本、多个字段争用同一历史名或目标版本与模块不匹配时，编译器给出诊断。验收入口为 `tests/effect_schemas.py` 和 `tests/version_reachability.py`。

字段转换可写为 `@[migrate("1.0.0", "2.0.0", "old", read_old, write_old)]`。两个名称解析到声明模块中的单参数自由函数。设字段当前类型为 `New`，历史类型为 `Old`，读取函数接受 `New` 或 `&New` 并返回 `Old`，写入函数接受 `Old` 并返回 `New`。用历史名构造或覆盖时执行写入转换，通过历史名读取时执行读取转换。按值读取拥有型字段会移动该字段，借用读取保留所有者，返回视图沿用读取函数签名的寿命。反射登记的字段可用 `t.field("old").read(&item)` 和 `t.field("old").write(&mut item, value)`。转换所得值如需取地址，应先绑定到局部变量。两代编译器的专项验收见 `tests/check_field_conversions.cmake`。

用 `--emit=exe` 编译完整程序时，普通函数体仍接受语义检查。Vyx 按入口、可见性、反射和显式保留事实标记符号，在降低到 LLVM 方言前运行 MLIR 的 `symbol-dce`。例如，只有未使用的私有函数调用某个外部库时，可执行文件可以在没有该库的情况下链接。分离编译继续发布对象供其他模块链接。

自由函数的迁移默认沿用所标注声明的函数名和签名。需要重命名时可写 `@[migrate("1.0.0","2.0.0",fromSig=fn sum(i32)->i32;,desc="改用 add")]`，使 `add(x: i32) -> i32` 承接 `sum@1.0.0(x)`。编译器在定义模块中解析旧签名的参数和返回类型，并检查与迁移函数的签名兼容；需要改变调用约定或转换值时，迁移函数用旧签名接收调用，再在函数体中调用新实现。字段和自由函数均接受可选说明 `desc="说明"` 或位置字符串；字段历史名仍为第三个参数。显式历史模块可用时优先从该模块解析；缺少历史模块时，可从当前模块的声明、版本和变体定位 Hook。调用复用目标函数的重载签名、借用检查和 Itanium 符号，仅显式标注的重载对旧名称开放。支持模块别名、声明别名和独立发布的 `.vyi`。

## 跨模块借用契约

`@[platform("linux", "windows")]` 选择匹配任一目标的声明。选择器可用完整目标三元组或其中一段，例如 `wasm32`、`aarch64`、`msvc`。模块分片、函数、类型、全局量和导入在依赖扫描和语义检查之前使用同一目标。项目模式使用目标的 `triplet`；直接调用编译器时默认使用 SDK 的宿主三元组。包含平台选择的接口记录实际三元组，`--interface-root` 按它筛选候选。用 `language.platform` 验收同名替代实现、未选中分片的依赖、接口发布和运行结果。

用 `@[platform(windows)] { ... }` 选择一组声明。块内声明沿用外部作用域，嵌套块须同时满足各层选择器。其他属性写在块内的具体声明上。平台选择先于异步声明降低和依赖扫描，诊断保留被选中声明在源码中的行列。

函数、记录、枚举、类型别名、常量、记录字段和固有方法默认对声明模块私有。同一模块的多个源文件共享访问权限。`pub` 等价于 `@[vis(world)]`，`private` 等价于 `@[vis(module)]`。`@[visibility(...)]` 与 `@[vis(...)]` 通用。`package` 匹配逻辑模块名首段，`friend("partner.client")` 授权指定模块。用 `&` 求访问范围的交集，用 `|` 求并集。交集优先，括号可以改变结合顺序。例如 `@[vis(package | friend("partner.client"))]` 允许包内模块和指定友元访问。对字段的构造、读取、写入和历史字段名访问均检查同一条规则。跨模块构造记录时，要能访问初始化的每个字段。

用 `module app.views;` 命名生产模块，`pub` 可标注自由函数、结构体、枚举、类型别名和标量常量。消费端用 `use app.views;` 导入。接口保留生命周期、参数名、默认值、可变形参写回所需的字段类型和固有方法。普通函数与析构器由生产端生成目标代码，泛型函数体随接口发布，消费端按定义模块解析其辅助函数、常量和记录。

模块身份取自 `module` 声明。同一模块的源文件可以分布在多个目录。普通导入开放所指模块的可见声明。导入逻辑前缀时，编译器和 CMake 按已登记的模块名展开子模块。例如 `use A;` 后可写 `B.C.read()` 访问 `A.B.C`。若同时导入的 `M` 也提供 `M.B.C`，该短名会得到歧义诊断，此时可写 `A.B.C.read()`，或用 `use M as other;` 后写 `other.B.C.read()`。模块别名也支持 `use app.views as views;` 和 `views::save(...)`。别名随定义模块的泛型上下文写入接口，ABI 和构建依赖沿用声明的模块名。

带版本的模块可在同一文件或不同文件中声明同名自由函数的多个变体。例如 `@[variant("fast")] pub fn add(x: i32, y: i32) -> i32` 与普通的 `add` 可以具有相同的签名。每个变体分别解析重载和泛型实例，接口发布保留变体选择器。函数变体的原生符号在函数名后使用 Itanium ABI tag。模块级变体仍支持将整个模块作为一个变体发布。

方法和关联函数也支持版本选择，例如 `counter.tick@1.2.3["fast"](2)`、`Counter::make@1.2.3["fast"](1)`。固有方法按所选变体检查重载、泛型、接收者借用及可见性；trait 中声明的变体拥有独立的派发槽，可经 `where` 约束或 `&dyn Trait` 调用。已登记的固有方法变体可以用同一带选择器的名称做反射查询和绑定。源码与分离链接验收见 `tests/check_method_variants.cmake`。

在 `use math;` 后，`add@1.0.0(1, 2)` 选择无变体的指定版本；`math.add@2.0.0["beta"](1, 2)` 指定版本和变体。`use beta = math.add@2.0.0["beta"];` 将该声明绑定为 `beta`，支持在公开泛型函数中调用并通过接口分离编译。未显式选择版本时，优先使用同名无版本模块；存在多个可见候选时须消歧。

分别构建时，先创建 `api` 目录，再运行以下命令。链接使用相同目标平台和 ABI 的生产端目标文件、消费端目标文件以及所需运行库。

```sh
vyxc views.vyx --emit=vyi -o api/model-api.vyi
vyxc views.vyx --emit=obj -o views.o
vyxc client.vyx --interface-root api --emit=obj -o client.o
```

接口可以移动或改文件名。`--interface-root DIR` 递归索引目录内的 `.vyi` 声明；`--interface FILE` 可重复指定确切的接口文件，两个不同文件声明同一模块会得到歧义诊断。CMake 的 `vyx_add_executable` 使用扫描出的逻辑模块依赖生成接口和对象任务，支持并行、循环依赖组和按接口内容增量重建。

已有依赖源码时也可运行 `vyxc client.vyx --module-source app.views=views.vyx --emit=exe -o client`。两代编译器都要运行 `language.modules` 测试，覆盖分离链接、返回借用、方法写回、私有依赖身份和析构。当前跨模块静态存储访问采用保守检查。类、trait、interface 和协议实现可通过接口分离编译。具体方法由实现模块提供，泛型方法和协议默认方法的函数体随接口发布。模块头中的 `pub use shapes;`、`pub use Number = shapes.Counter;` 和 `pub use shapes as original;` 分别重导出公开声明、指定声明别名和模块别名。消费端仍须满足原声明的可见性。跨模块构造、动态派发、泛型约束和多层重导出由 `tests/check_public_contracts.cmake` 验收。

## 编译器存储

[`driver/main.vyx`](compiler/driver/main.vyx) 创建 `CompilerSession`，并把它传给驱动。需要读取上下文的函数接收 `cx: &CompilerSession`，更新会话字段时使用 `cx: &mut CompilerSession`。会话参数放在必填参数末尾、可选参数之前。独立算法只接收其所需的输入。解析器、声明、类型、控制流、诊断、目标和 SDK 缓存均属于会话。

同一个会话的嵌套检查用 `CompilerSnapshot::capture(cx)` 和 `saved.restore(cx)` 保存和恢复当前状态。普通快照共享底层表。重载候选和无入边的计数循环更新子句用 `CompilerSnapshot::probe(cx)` 隔离局部绑定、SSA 值和函数入口，再用 `saved.restore(cx)` 回滚。这样即使循环体必定退出，更新子句仍会报告类型错误，也不会改变后续活跃代码的 SSA 编号。跨编译请求要创建新会话。[`bootstrap.sessions`](tests/compiler_sessions.vyx) 在同一线程和同一存储作用域交错编译两份源码，检查符号、语法位置、语法树、MIR 和目标选择。

每次驱动调用先用 `StorageScope::enter()` 建立存储作用域。AST 节点和其他可复制记录按页分配，地址在该次调用结束前稳定。具名表与宿主缓冲区随作用域释放。宿主 ABI 与旧列表的数字句柄只在当前作用域有效，不能传给其他线程或带到下次编译。嵌套调用返回后恢复外层存储。用 `bootstrap.vec` 验收跨页分配、嵌套调用、四个并发线程的隔离和非法访问诊断。

## 项目构建与线程后端

用 `vyxc file.vyx --emit=syntax` 检查单个源文件的 token、定界符分组和注释。每行依次列出节点编号、父节点编号、种类、起始字节和结束字节。区间按原始 UTF-8 文件计数，包含起点并排除终点。普通注释和文档注释分别标记为 `comment` 和 `doc`。

`--emit=ast` 和 `--stop-after-parse` 解析给定源码的原始语法，支持多个文件。每个 `file` 行给出文件编号及路径，后续节点依次给出节点编号、父节点编号、种类、起止字节和语法锚点字节。节点编号以文件为单位，区间以原始 UTF-8 字节计数。缺少或错配的定界符对应 `error` 节点。原始 AST 保留平台属性和异步声明，正常编译在模块展开后的 token 上构建同一种树。节点类型由 `AstKind` 表示，直接通过 `*AstNode` 关联父节点和子节点，只有序列化时才分配前序编号。

前端沿子节点和兄弟链遍历声明及块内语句。`AstTree.block_at` 校验语法树根节点身份，按左花括号的位置查找块，允许泛型实例乱序访问函数体。绑定、返回、赋值和尾表达式使用语句节点的种类、运算符锚点或结束位置。
表达式在建树时确定运算符、结合顺序、匹配对象和分支。叶节点保存源位置、拼写及其在操作数开头和后缀位置的角色。`AstWalk` 沿左子树找到第一个操作数，再按父节点和右子树的关系求值。`ExpressionLowering` 负责运行时、编译期和类型维度共用的算术、转换、逻辑短路和管道分派。运行时短路产生控制流，编译期跳过未选中的计算并检查类型。重载、借用和单态化的结果只属于当前语义会话。

泛型实例、默认实参和控制头可以按源码位置重新进入子树。单独请求的片段及派生代码由同一套 AST 解析器建树。新生成的语法按需建立索引，撤销临时片段前用 `AstTree.forget` 同步撤销对应区间。计数循环更新子句用会话里的结束位置表示虚拟分号，原始右括号保持不变。预处理读取词法输入。建树后，`SyntaxSite` 引用稳定的 AST 叶节点或类型节点，源区间用于诊断和定位延迟片段。语法层处理分隔符，语义层不推进词法输入。

`SignatureSyntax` 引用泛型列表、形参列表、返回类型与约束。普通调用和编译期调用使用同一套绑定规则，默认值保留表达式树。闭包的捕获列表与参数列表各自成组，回调推导可以读取显式类型。`dyn` 的对象安全检查递归检查接收者以外的类型，包括数组、元组与嵌套回调。用 [`tests/dynamic.vyx`](tests/dynamic.vyx) 验证带显式寿命和数组参数的动态派发，用 `tests/check.cmake` 验证数组内部的分号不会截断签名检查。

`AstType` 保留类型名、借用及寿命、指针、数组、元组、函数签名、动态 trait、嵌套类型和类型实参。泛型中的类型与常量可能同名，建树时保留可用的语法解释，实例化时按形参和当前作用域选择。`TypeResolver.resolve` 接收节点并返回 `ResolvedType`，不会将某次实例化的结果写回语法树。数组长度、维度、包下标和常量实参使用表达式子树。显式泛型调用、布局查询、反射和外部数据访问共用类型实参树。普通调用允许常量或包展开，单类型内建调用在语法阶段检查实参个数和种类。`Type.of(T)` 在调用下保留类型子树。类的基项和嵌套别名直接保留类型树。`ImplSyntax` 记录泛型形参、协议、目标类型和 `where` 约束，供协议收集、方法注册和编译期分派使用。普通实现块的每个成员保留可见性、方法签名和函数体，或静态成员的类型与初始化表达式。方法登记与编译期查找共享这些节点。编译期派发和重载选择通过 `SymbolId<CtMethodPlan>` 传递调用计划，析构探测单独返回匹配状态。协议声明和实现共用 `ProtocolSyntax`。父协议保留独立的类型子树，方法、关联类型和常量分别保存签名、类型节点和初始化表达式。内建 `Iterator` 在文件结束符后使用相同的前端语法，用户自己的同名声明优先。文件级类型别名、常量和静态变量在建树时进入同一份 `FileBindingSyntax` 索引，分别在原来的登记阶段绑定名称。泛型常量形参和嵌套静态变量不会进入文件作用域。关联类型、关联常量和静态字段保存类型或初始化表达式树，解析结果按当前实例缓存。用 `driver.pipeline` 检查类型节点的父子关系，用 `bootstrap.sessions` 清空词法表后重复解析同一棵树，用 [`tests/ast_types.vyx`](tests/ast_types.vyx) 验证两代编译器的真实执行结果。

`bootstrap.sessions` 在建树后覆盖词法表，修改树上的运算符，再核对常量、数组维度和 MIR 的结果。`driver.pipeline` 检查嵌套结构和 320 个连续运算符。[表达式回归用例](tests/ast_expressions.vyx) 由两代编译器分别编译执行。

`--emit=mir` 查看类型、实参、符号、借用、移动、清理、投影和基本块。MIR 输出中的 `source` 行记录函数的源码路径及 UTF-8 字节区间，`site` 行记录语义事实的编号和对应语句的起始字节。`--stop-after-sema` 输出零优化级别的 MIR，`--emit=hir` 是该输出的兼容入口。

函数入口的 `MirEntry` 按顺序记录栈槽、静态地址和临时值析构标志的初始状态。函数体的基本块按 `MirInstruction` 的下标记录范围。`Load`、`Store` 和 `Binary` 保留地址、值、类型和操作数。`Literal` 保留整数值、浮点位模式或 128 位整数的符号和幅值。`Call` 引用当前函数的操作数表，按 ABI 顺序保存求值完成的 SSA 编号。间接调用的代码地址与实参分开保存。

转换、聚合投影、指针偏移、原子操作和数值计算使用 [`MirOpcode`](compiler/ir/operations.vyx) 和相同的操作数表。验证器检查操作数范围、数量、结果编号和区域要求。[代码生成](compiler/codegen/lower.vyx) 负责将操作码映射到 MLIR 方言并写入函数体。类型布局、属性及 Linalg 的嵌套计算区域仍由专用的目标代码准备。`MirMode::Detached` 用于重载探测和没有入边的循环更新子句，保留类型检查并隔离指令流。

每个函数用 [`CompilerTable<MirValue>`](compiler/ir/values.vyx) 管理 SSA 值。编号只在所属函数内有效。类型、借用来源、成员借用、指针来源、捕获的写权限、析构标志、泛型模式、非对齐访问和栈槽提升资格保存在同一条记录中。重载探测通过 `fork()` 复制表中的记录，共享已有的不可变来源集合。探测期间新增的 SSA 值和静态地址缓存随探测结束一起丢弃。

验证器检查入口记录、指令区间、调用参数和 SSA 编号。借用检查通过后，常量传播从 MIR 字面量建立初始常量表，为可提升的局部存储分配仅在本次分析中有效的编号，再沿控制流传播。代码生成阶段把上述指令降到 MLIR，保留非对齐访问、原子顺序和易失属性。用 `bootstrap.sessions` 检查两层重载探测的回滚和后端接收的指令，用 `driver.pipeline` 验收优化前后的行为。

每个函数在 `mir_verify` 验证基本块后运行独立的所有权检查。检查器以绑定身份和块内事件顺序查找可达的后续使用，重新定义会终止旧值的活跃区间，循环回边可以回到同一块的前半段。`BorrowWalk<T>` 独立保存遍历状态。同一份图可以重复检查，也可以交错查询。用 [`bootstrap.borrow`](tests/borrow_checker.vyx) 单独编译和测试检查器。

检查器核对回边与循环入口的移动、初始化和成员借用状态，并检查向聚合自身、静态存储或裸指针写入的借用。析构或 `defer` 读取的借用保留到清理点。数组和迭代器持有的借用保留到对应的循环退出，包含以 `break` 或 `return` 结束的路径。静态存储的调用效果在跨函数汇总时复核。所有权检查先于常量传播，输出格式及优化等级不影响检查。只解析语法或导出 AST 时不运行语义检查。用 `tests/ownership.vyx` 和 `tests/check.cmake` 覆盖分支、循环回边、覆盖写入、诊断位置和出错时保留已有文件。

语义检查和单态化完成后交付 `CheckedMirModule`，用类型化的表直接持有 `CheckedMirBody`。每个函数包含 SSA 类型、基本块、指令范围和已验证的终结指令。`MirTerminator` 的各个变体分别承载跳转目标、条件分支或返回值。验证器拒绝尚未封闭的块，并把有效目标解析成 `FlowEdges`，供借用检查、常量传播和可达性分析使用。Codegen 读取已验证的函数，按目标 ABI 生成 MLIR 基本块，并释放已消费的块缓冲区。底层指令与 ABI 辅助入口复用目标操作描述。AST 和 MIR 输出在 Codegen 前交付。
`--mir-opt=0` 保留初始控制流。正级别在 MIR 的可执行边上传播 `i32` 和 `bool` 常量，同一局部存储在各条可达路径取得相同常量时可以折叠后续读取。取过地址的存储保守处理。MIR 折叠已知条件、跳过仅含无条件跳转的中转块，随后剔除不可达块。条件求值产生的调用仍会执行。原生降低前还会运行 MLIR 优化。`--llvm-opt=0..3` 独立选择 LLVM 优化级别，正级别由 `vyxc` 通过 LLVM C API 运行对应流水线。新版 Clang 生成的 DCI 异常适配 IR 若使用 LLVM 18 无法读取的语法，由配套的 Clang 完成优化。用 `driver.pipeline` 对照各阶段产物和程序行为。

`vyxc opt input.ll --passes 'function(mem2reg,instcombine)' --emit=bc -o optimized.bc` 直接运行 LLVM SDK 流水线。输入也可为 bitcode，输出可选 `--emit=llvm`。用 `-O0` 至 `-O3` 选择 LLVM 预设流水线，省略时为 `-O2`。`.mlir` 输入使用 MLIR SDK，可以输出优化后的 MLIR，也可用 `--emit=llvm` 降低并翻译。Android 应用运行库用这一入口降低 `memory.mlir`。优化验证输入和结果，成功后交付产物。

多处提前返回可能为存活的 `String` 等所有者生成大量析构分支。MLIR 18 在提升栈槽后处理这些分支的开销很高。当任一函数超过 2,048 个 MIR 基本块，或基本块数与栈槽数的乘积超过 65,536 时，该编译单元保留 MIR 优化，MLIR 逐函数传播常量并在模块内消除公共子表达式。栈槽提升与控制流化简交给用户指定的 LLVM 优化级别。其余编译单元照常执行 MLIR 的 `mem2reg` 和 `canonicalize`。

`language.combinations.optimized` 用种子 2 检查两级优化、原生运行和借用冲突诊断。可用 `python tests/combinations.py --compiler <vyxc> --seed 20261210 --cases 1 --steps 30 --mir-opt=2 --llvm-opt=0 --timeout 300` 重放大函数回归。

`compiler/Vyx.toml` 将编译器源码树声明为可执行目标 `vyxc`。在 `compiler/` 下运行 `vyxc build -j4` 即可构建。仓库根目录的 `Vyx.toml` 也提供原有的根目录入口。

宿主 SDK 构建到 `build/` 后，可在仓库根目录运行 `ctest --test-dir build -R bootstrap.project_fixed_point --output-on-failure` 验收项目模式自举。测试以宿主编译器读取 `compiler/Vyx.toml` 生成第一代，再由第一代读取同一清单生成第二代。每代使用独立的空构建目录，共用宿主运行库和工具链。测试逐字节比较各模块接口、对象文件和最终的 Release 可执行文件，并用第二代编译运行 `tests/native.vyx`，检查输出 `AB` 和退出码 `42`。

手工构建时可用 `--build-dir PATH` 选择各代的构建根目录，用 `--artifact-file FILE` 取得下一步要执行的编译器路径。两个参数的相对路径均相对于调用命令时的工作目录。

在空目录的父目录执行 `vyxc new hello`，进入 `hello` 后执行 `vyxc build -j4`。项目清单名为 `Vyx.toml`。项目工具使用 CMake、Ninja、Clang，以及宿主 SDK 的原生调度库。

```toml
[project]
name = "demo"
default = "app"

[targets.math]
kind = "static"
sources = ["lib/*.vyx"]

[targets.app]
kind = "exe"
sources = ["src/main.vyx"]
deps = ["math"]

[hooks]
pre-build = ["scripts/generate.vyx"]
post-build = ["scripts/check.vyx"]
```

`sources` 可以列出 Vyx、C、C++ 文件或通配符。清单中的顺序决定同名模块各部分的顺序，每个通配符内部按路径排序。Vyx 源文件声明逻辑模块名，`use` 解析导入，跨目标导入通过 `deps` 声明。项目也可通过 `project.schemas` 注册属性 schema。

| 目标 kind | 构建产物 |
| --- | --- |
| `exe`、`static`、`shared`、`object` | 本机或指定三元组的可执行文件、静态库、共享库、单个对象文件 |
| `wasm` | 默认以 `wasm32-unknown-unknown` 生成独立的 `.wasm` 模块。使用 wasm-ld 链接，`exports` 可列出允许导出的函数 ABI 符号 |
| `nvptx` | 默认以 `nvptx64-nvidia-cuda` 生成 `.ptx`。用 `--target-cpu sm_75` 选择 GPU 架构，`kernels` 可列出返回 void 的函数 ABI 符号作为内核入口 |

`nvptx` 项目在 PTX 同目录生成 `目标.ptx.h` 和 `vyx_cuda.h`。宿主 C/C++ 包含前者即可将设备镜像嵌入程序。例如目标名为 `gpu`、内核 ABI 符号为 `update` 时，先调用 `vyx_gpu_open(&module, 0)`，再以 `vyx_gpu_launch_update(&module, grid, block, shared_bytes, ...)` 传参启动。用 `vyx_cuda_synchronize` 等待异步执行，用 `vyx_cuda_close` 释放模块。头文件列出每个参数的偏移、字节数和对齐；按值聚合参数传入指向相应字节数的宿主存储。程序在 Windows 和 Linux 运行时加载 NVIDIA 驱动，Linux 宿主可用 `-ldl` 链接。宿主程序可分发到具有兼容驱动和设备的机器。

已有 PTX 文件时，`vyxc cuda-bundle input.ptx -o gpu.ptx.h --name vyx_gpu` 生成同一套启动器，可与 SDK 的 `runtime/cuda/vyx_cuda.h` 一同使用。单独检查设备链接可运行 `vyxc ptx-link --flag --target=nvptx64-nvidia-cuda --flag -march=sm_75 --kernel update --save-llvm linked.ll -o gpu.ptx kernel.bc support.a`，得到带 `ptx_kernel` 调用约定的链接后 LLVM IR 和对应 PTX。主机 ABI 符号沿用 Vyx 的 Itanium 编码。

Web SDK 的三个入口均通过 `vyxc web` 调用。WASI 和 Emscripten 支持无参数或带 argc/argv 的 `main`，由编译器在 MLIR 中生成 CRT 所需的 `__main_argc_argv` 入口。可以用 `--library` 链接目标 ABI 的额外库。WASI 可设置 `WASI_SDK_PATH`，Emscripten 可设置指向已初始化 SDK 的 `EMSDK`。

```sh
vyxc web wasi command.vyx --sysroot /sdk/wasi-sysroot -o command.wasm
vyxc web emscripten command.vyx --sysroot /emsdk/upstream/emscripten/cache/sysroot -o command.wasm
vyxc web webgpu tests/web/triangle.vyx --shader tests/web/triangle.wgsl -O2 -o site
```

用 HTTPS 或本机 HTTP 提供 `site/` 即可运行浏览器示例。当前浏览器宿主创建单个 WebGPU 渲染管线，将 WGSL 的 `vertex_main` 和 `fragment_main` 设为入口，由网页宿主执行 Wasm 入口并绘制 WGSL 预览。CMake 配置项 `VYX_TEST_WASI_SYSROOT` 和 `VYX_TEST_EMSCRIPTEN_SYSROOT` 指向各自 sysroot 时，`build.web.*` 会通过 Node 的 WASI Preview 1 运行命令。配置 `VYX_TEST_BROWSER` 为支持 WebGPU 的 Chromium 路径可同时检查实际渲染提交。

`[project]` 接受 `name`、`version`、`description`、`authors`、`license`、`repository`、`homepage`、`keywords`、`default`、`schemas`。版本采用 SemVer。运行 `vyxc metadata` 可取得解析后的项目及传递依赖的 JSON。

```toml
[dependencies]
math = { path = "../math", target = "math", version = "1.2.0" }

[build-dependencies]
schema = { path = "../schema", target = "schema_lib" }

[targets.app]
sources = ["src/**/*.vyx"]
deps = ["math"]

[scripts.generate]
sources = ["build/generate.vyx", "build/emit.c"]
deps = ["schema"]
args = ["src/generated.vyx"]

[scripts.verify]
target = "check"

[targets.check]
sources = ["build/check.vyx"]

[hooks]
pre-configure = ["generate"]
post-build = ["verify", "build/finish.vyx"]
```

包别名用在目标或脚本的 `deps` 中。Vyx 代码按库声明的模块名导入。依赖可引用相对 `path`、带完整提交 SHA 的 `git` 和 `rev`，或注册表中的包。例如 `[dependencies]` 下的 `math = {package="algebra", version="^2.0.0", target="lib"}` 将发布包绑定为本地别名。省略目标时使用依赖的默认目标或唯一目标。`[build-dependencies]` 使用相同语法，供宿主构建脚本使用。

在已提交 `Vyx.toml` 的 Git 包根目录运行 `vyxc publish --registry DIR`，会将当前提交发布到 `DIR/<包名>.git` 的 `v<版本>` 标签。首次发布会创建本地裸仓。指定 HTTPS 或 SSH 基址时，需要服务端预先提供相应 Git 仓库及推送权限。相同版本的标签不能由发布命令改指另一个提交。`--registry` 或 `VYX_REGISTRY` 设置默认来源，依赖也可写 `registry="..."`。

`vyxc resolve` 和 `vyxc metadata` 通过编译器内的解析器选择每个传递包的版本、写入 `Vyx.lock` 并输出包与依赖边的 JSON。支持完整 SemVer、`*`、`^`、`~`、比较及区间交集。约束需要显式选中相同主、次、补丁版本的预发布系列，才会选择预发布版。默认优先保留兼容的锁定版本；`resolve --update` 重新选取，`--locked` 验证已有锁且不改写。提交缓存在 `.vyx/packages/`，完整缓存可用于离线锁定构建。回归测试 `build.registry` 覆盖发布、重名版本保护、约束回溯、并发和离线解析。

脚本按 `pre-build → pre-configure → post-configure → pre-compile → post-compile → pre-link → post-link → post-build` 执行。同一阶段可列多个脚本，按数组顺序串行执行；失败会结束当前构建。增量构建也运行已声明的阶段。为多个架构一起构建时，每个架构分别经历各阶段。在 `pre-configure` 或更早阶段生成参与模块扫描的源码。`post-link` 和 `post-build` 可读取 JSON 对象 `VYX_ARTIFACTS`。所有脚本均在所属包目录运行，可读取 `VYX_BUILD_PHASE`、`VYX_PROJECT_NAME`、`VYX_PROJECT_VERSION` 和 `VYX_PROJECT_METADATA`。

简单的单文件钩子可以直接写文件路径。需要模块导入、静态库、动态库或原生链接参数时，用 `[scripts.名称]` 声明普通宿主程序的源文件、`deps`、`libs` 和 `link_args`，也可用 `target` 复用已有可执行目标。多文件 Vyx 脚本使用普通项目模块声明。脚本可使用普通包和构建依赖，交叉编译时按宿主 ABI 选择脚本的系统配置。

在 `sources`、`libs`、`libraries` 和预构建目标的 `artifact` 中，`@build/` 表示本次构建的 `VYX_BUILD_DIR`。脚本可在其中按包名创建子目录，写入生成的源码、契约和原生库。使用 `VYX_CMAKE`、`VYX_NINJA`、`VYX_BUILD_CLANG`、`VYX_BUILD_MLIR_OPT`、`VYX_BUILD_HOST` 和 `VYX_BUILD_JOBS` 取得驱动选择的工具、宿主三元组和任务数。

[std:logger](stdlib/logger/README.md) 的导入签名随包保存在 [native/bindings.vyx](stdlib/logger/native/bindings.vyx)。构建脚本只用 DCI C++ Adapter 提取目标契约和实例化模板，将声明原样放在契约旁。Vyxc 从契约解析本机链接名，校验签名和借用布局。升级 spdlog 时同步核对声明。用 `language.dci_records` 验收自动实例化和借用视图，用 `build.logger` 验收真实 spdlog 构建与声明复用。

`vyxc build --target app -j8 --artifact-file product.txt` 选择目标、限制并行编译数并写出产物绝对路径。`vyxc run --target app -- arg1 arg2` 在项目目录运行宿主可执行目标，保留程序退出状态。驱动直接向程序传递第一个 `--` 之后的参数，保留空字符串、分号和后续的 `--`。Windows 从原始宽字符命令行传递参数。`--manifest` 可指定其他清单路径。每次构建按声明顺序在项目目录编译并运行 Vyx hook，前置 hook 可生成源文件，后置 hook 在所选产物构建成功后运行。hook 可读取 `VYX_PROJECT_ROOT`、`VYX_BUILD_DIR`、`VYX_BUILD_TRIPLET`、`VYX_BUILD_TARGETS`。单目标后置 hook 还可读取 `VYX_ARTIFACT`。

### 原生库与系统配置

```toml
[project]
name = "desktop"
default = "app"

[targets.app]
sources = ["src/main.vyx"]

[targets.app.systems.windows]
sources = ["src/window_win32.vyx"]
libs = ["user32", "./vendor/windows/graphics.lib"]

[targets.app.systems.linux]
sources = ["src/window_linux.vyx"]

[systems.linux]
libs = ["dl"]

[systems.android]
libs = ["log"]

[platforms."aarch64-linux-android24"]
sysroot = "sdk/android/sysroot"
```

`libs` 可写在 `[project]`、目标、脚本及其适用的系统配置中。每项可以是链接器库名，例如 `user32`，也可以是含目录分隔符的相对路径或绝对路径。清单同目录的库用 `./` 开头。库文件路径相对于声明它的包的清单目录，并参与增量链接检查。原有的 `libraries` 按文件路径处理，`link_args` 接受链接器参数。静态库和预构建目标的链接要求会传给使用它们的目标。WebAssembly 可用库名及 `link_args` 中的搜索路径，NVPTX 使用 bitcode 或归档的文件路径。

`[systems.名称]` 与 `[platforms."三元组"]` 支持 `libs`、`libraries`、`link_args`、`cpu`、`sysroot`、`runtime` 和 `parallel_runtime`。构建图使用入口包的工具链设置。列表按作用域追加，精确三元组的标量设置优先于系统段，命令行的 `--target-cpu` 和 `--sysroot` 优先级最高。依赖包的库和链接参数随所属目标生效。

`[targets.名称.systems.系统]` 与 `[scripts.名称.systems.系统]` 可以追加 `sources`、`deps`、`libs`、`libraries` 和 `link_args`。预构建目标的系统段可指定 `artifact` 并追加 `interfaces`。系统名取自目标三元组，例如 `windows`、`linux`、`android`、`macos` 和裸 `wasm`。带 Android API 号的三元组选择 `android`，带 Darwin 版本号的三元组选择 `macos`。钩子通过 `VYX_BUILD_SYSTEM` 读取当前构建产物的系统。

使用 `--triplet aarch64-unknown-linux-gnu` 选择目标 ABI。Clang 探测目标指针宽度、标量对齐和实际三元组。需要 Vyx 运行库的交叉链接须提供目标 ABI 对应的运行库。目标架构与工具链设置隔离在 `.vyx/build/` 下。用 `build.system_profiles` 验收库名、库路径、系统选择和交叉编译钩子。

项目模块接口、Vyx 对象、C 和 C++ 翻译单元均通过 `runtime/parallel/` 的原生工作窃取任务图调度。`-j` 限制单次构建的并发回调数。每个 Vyx 编译任务使用独立编译器进程，接口内容不变时保留时间戳，依赖它的消费者可复用已有对象。项目支持 `-O0` 至 `-O3` 与独立的 `--mir-opt`、`--llvm-opt`，编译产物按目标和优化配置缓存。CMake 与 Ninja 编排依赖和增量构建，归档与链接通过 `vyxc link` 调用目标工具。开发 Vyx 线程库时继续采用原生并行后端，宿主构建器与目标程序分别使用适合各自 ABI 的库。

### 项目增量构建与 Cargo 依赖

`vyxc build` 在目标工作目录中保存模块扫描结果、任务图和每个任务上次成功检查的时间。输入内容未变时跳过依赖扫描与 CMake 配置。首次扫描和变更扫描会合并多个文件交给 `--emit=deps`，多文件输出为按输入顺序排列的 JSON 字符串数组，单文件保留原有文本格式。改动函数实现会重编所属模块，只有发布的接口发生变化时才会触发依赖它的模块重编。构建钩子仍按声明执行。

在 `Vyx.toml` 中声明 Cargo 库，再将依赖别名放入目标的 `deps`。以下项目可在 `src/main.vyx` 里写 `use native.math;` 并直接调用导入的 `add`。

```toml
[project]
name = "client"
default = "app"

[dependencies.rs]
cargo = "rust/Cargo.toml"
package = "math-api"
module = "native.math"
items = ["add"]

[targets.app]
sources = ["src/main.vyx"]
deps = ["rs"]
```

`cargo` 指向相对清单目录的 Cargo.toml 或其父目录。工作区用 `package` 选包，允许完整包 ID。省略 `module` 时用依赖别名，省略 `items` 时提取 Adapter 支持的公开项目。可配置字符串数组 `features` 和布尔值 `default-features`、`locked`、`offline`。命令行 `--locked` 也传给 Cargo。Rust 包的版本解析由 Cargo.lock 管理。`[build-dependencies.别名]` 可供宿主构建脚本在自己的 `deps` 中引用。

只有选中相应依赖的目标需要 Cargo、rustc、rustdoc、与 rustc 产物兼容的 Clang 和独立 DCI 工具链。可用 `VYX_DCI_TOOL` 指定 `dci.py` 路径，`VYX_PYTHON` 指定其解释器。工作目录下 `cargo/<别名>/` 保存契约、绑定、静态库及 Cargo 编译缓存。重复构建时校验源文件、锁文件、工具链、构建脚本声明的输入及产物，命中缓存时跳过 Adapter、Converter 和 Cargo。用 `build.project` 和 `build.cargo` 验收。

## SDK 测试框架

测试项目依赖 `std:testing` 后用 `use std.testing;` 导入。将测试作为普通可执行目标运行。`TestSuite` 注册具名函数和拥有静态捕获的闭包，`run(prefix, repeat)` 返回独立的报告。全部通过返回 0，断言失败返回 1，没有执行用例返回 2。可调用 `to_json()`、`to_junit()` 导出结果。`Mock<A,R>` 保存移入的实参并按顺序提供借用。`benchmark` 使用单调时钟，预热和校准都不计入样本。用 `tests/stdlib_testing.vyx` 和 `build.stdlib` 验收，详见 [std:testing](stdlib/testing/README.md)。

## SDK 终端、密码学、压缩与 Windows 接口

通过 `build.sdk_packages` 验收 [std:format](stdlib/format/README.md)、[std:miniz](stdlib/miniz/README.md) 和 [std:win32](stdlib/win32/README.md)。[验收脚本](tests/sdk_packages.py) 在构建目录生成客户端清单，使用当前工作树的 SDK 编译 [format](tests/stdlib_format.vyx)、[miniz](tests/stdlib_miniz.vyx) 和 [win32](tests/stdlib_win32.vyx) 的用例，检查锁文件、模块接口、原生链接、实际输出及非法借用的诊断。

- 终端按标准输出和错误输出分别判断是否着色。验证管道重定向、强制着色、Unicode 文本和 POSIX 伪终端。
- 压缩库直接绑定随包提供的 miniz C 源码。升级时同步核对 `ZipState`、`FileStat` 和错误码，运行独立 zlib、ZIP 读写及损坏输入测试。读取器借用压缩包，写入器由 `finish()` 消费。
- Windows 动态库接口归入 `std.win32`。`Symbol` 的寿命不能超过所属 `Library`。非 Windows 目标用 `supported()` 检查平台，具体调用用 `@[platform(windows)]` 隔离。

检测到 OpenSSL 3 时，另用 `build.security` 验收 [std:security](stdlib/security/README.md)。CMake 可通过 `OPENSSL_ROOT_DIR` 指定安装前缀。用已知结果检查摘要、HMAC、PBKDF2、认证加密和 Ed25519，逐字节篡改密文封装并确认认证失败后没有明文返回。标准库直接调用 `libcrypto`，Python 仅用于运行测试。

`build.security` 还会编译 `tests/stdlib_sdk_combined.vyx`。这个程序同时使用四个包，刻意只间接依赖 `std:collections`。原生链接时完整的容器库需先于运行库中的自举容器实现参与符号解析。调整项目依赖图时请保留这个组合测试。

## SDK 原生图形

[std:cacao](stdlib/cacao/README.md) 直接导入上游 `Cacao.hpp` 的类和成员。用 `stdlib/cacao/build/api/`、`stdlib/cacao/build/{device,buffer,render}.toml` 及后端清单选择原生成员、描述符和字段操作。C++ Adapter 的 `--member-api` 生成 `cacao.dcib` 和编译期 `dci-cacao.bc`。[native/bindings.vyx](stdlib/cacao/native/bindings.vyx) 是纳入版本管理的 `std.cacao.native` 声明。构建时只原样复制，禁止根据当前 SDK 覆盖签名。后端专用类型和方法用 `@[dci_feature("后端名")] { ... }` 分组，契约必须显式声明该后端启用或关闭。Vyxc 校验接收者、参数、返回值和析构责任，生成目标代码前必须消除所有成员操作占位符。不要引入 CacaoC、转发函数库或手写释放入口。保持生成物位于构建目录内。使用 `VYX_CACAO_SDK` 时提供匹配的 C++ 和 Slang 头文件，使用 `VYX_CACAO_SOURCE` 时从源码构建。默认按目标从 Cacao Releases 下载含 Slang 的预编译库、头文件及对应的后端依赖，校验 SHA-256。

`std.cacao` 的公开声明在 [api/](stdlib/cacao/api/)。按 Cacao 的公开头文件保留类、方法、重载、字段和枚举名。Builder 和 EasyContext 在 Vyx 中组合这些接口。使用者只接触普通 Vyx 类型，底层 DCI 对象是私有字段。原生共享资源可显式 `clone()`，`Queue.Submit(&cmd)` 按 C++ 约定借用，调用者必须保留资源直至完成。窗口示例用 `vyxc run --target window -- --once` 在 Windows 隐藏窗口绘制一帧。Linux 发布包固定 Xlib，自建 SDK 的 `VYX_CACAO_WSI` 可设为 xcb、xlib 或 wayland，源码构建、头文件与 SDK 的窗口系统必须一致。按 `Device.h` 和库导出决定扩展接口，用 [直接调用测试](tests/stdlib_cacao_api.vyx) 验证类型、构建器、反射、回调、绘制及呈现。Cacao 原生缺陷在 [Cacao 仓库](https://github.com/NGLSG/Cacao) 修复，更新 [releases.cmake](stdlib/cacao/build/releases.cmake) 的固定提交与各平台归档校验值。Android ARM64 API 29 起使用 `aNativeWindow`，以 NDK Clang 提取 ELF 契约。设置 `ANDROID_NDK_HOME` 和 `VYX_ANDROID_PARALLEL_RUNTIME` 后用 `build.cacao_android` 检查链接与依赖。`tests/cacao/check_api.cmake` 调用 Clang 解析当前 SDK 的公共头文件，核对已发布 `.vyi` 的类型、成员名、重载数量和枚举值。上游版本升级时核对 D3D11 帧槽复用、Vulkan 资源释放、反射绑定合并和后端条件。

`std.cacao.offscreen` 提供图形资源借用设备的离屏接口。显式录制示例见 [cacao-triangle](examples/cacao-triangle/main.vyx)。`Queue.Submit` 消费编码器，由提交队列保留原生资源，直至该队列 `WaitIdle` 或析构。快捷绘制方法走同一条命令路径并等待完成。原生拥有者的移动只转移析构责任。只有共享对象提供显式 `clone()`。编译器在作用域退出和错误路径上按契约执行析构，禁止用户读取或构造 `_native`。设置 `VYX_CACAO_TESTS=vk` 后运行 `build.cacao`，Windows 可从 `vk,12,11,gl,wgpu` 选择 SDK 支持的后端。五个后端都通过 `read_rgba8()?` 从左上角开始按行读回紧密排列的像素。测试涵盖契约签名反例、资源借用、跨设备拒绝、缓冲区读写、显式录制、提交前释放输入、索引绘制的颜色与方向、清屏后重绘和管线缓存。Vulkan 还检查 CPU 映射、描述符集在录制和提交期间禁止改写，并对比原生复制和计算着色器的结果。安装验证层后可设置 `VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation` 检查资源释放和同步。无 GPU 时可用 `language.dci_members` 验证独立 C++ 对象、虚派发、异常和最后一次释放。升级上游时同时核对后端操作清单、原生枚举值和归档校验值。

Windows 图形构建按 Cacao.dll 的实际导出选择 `d3d11`、`d3d12`、`opengl` 和 `webgpu` 对应的 DCI 清单与 Vyx 源码。测试用 `VYX_CACAO_TESTS=vk,12,wgpu` 检查含 Dawn 的 SDK，在开启 `VYX_CACAO_OPENGL=ON` 的源码构建上用 `gl,11`。启用 `VYX_CACAO_D3D12=ON` 可按源码编入 D3D12，用 `VYX_DXC_BIN` 指定 DXC 运行库目录。扩展 SDK 的 D3D12 测试需要包含 `ResourceState::ShadingRateSource` 的 Cacao 版本。用 Cacao 的 `Resources.D3D12.Sparse` 和 `Resources.D3D12.VRS` 检查映射、解除映射和重复上传的 GPU 读回。使用匹配硬件时，以 `VYX_CACAO_TESTS=vk,11,12,wgpu` 和 `VYX_CACAO_EXTENDED_TESTS=12` 验证稀疏纹理、无绑定描述符、VRS 和 GPU 计时。所有后端都要检查绘制、清屏、非对齐行距、再次绘制和设备切换。Windows 原生 WebGPU 和浏览器构建单独验收。

## SDK 分配器、位操作与语义版本

项目依赖 `std:std` 后可以分别导入 `std.alloc`、`std.bits`、`std.semver` 和 `std.reflect`。用 `tests/stdlib_alloc.vyx` 检查超对齐、分配失败、扩缩容和释放，用 `tests/stdlib_bits.vyx` 及 `language.numeric_data` 对照有符号和无符号 128 位运算。用 `tests/stdlib_semver.vyx` 检查优先级、哈希和约束。语义版本组件按十进制文本比较，不受机器字长限制。详见 [std:std](stdlib/std/README.md)。

## SDK 容器与反射

在应用的 `Vyx.toml` 声明 SDK 依赖，并把依赖别名列入使用它们的目标。

```toml
[dependencies]
collections = "std:collections"
algorithm = "std:algorithm"
reflect = { sdk = "std:std", version = "0.1.0" }

[targets.app]
kind = "exe"
sources = ["main.vyx"]
deps = ["collections", "algorithm", "reflect"]
```

Vyx 源文件用 `use std.collections;`、`use std.algorithm;` 和 `use std.reflect;` 导入模块。SDK 包随编译器分发。`VYX_STDLIB` 可指定标准库包目录所在的位置。锁文件记录 SDK 身份、目标和版本，移动 SDK 后仍可用 `--locked` 构建。

`Vec<T>` 使用连续存储。普通空向量在首次写入时分配，扩容时优先使用同一分配器的 `realloc`，并保持高对齐元素的对齐。通过 `push`、`pop`、`remove` 转移元素，`try_reserve` 报告扩容失败，原内容和容量仍可用。`truncate` 与 `clear` 释放移出的元素并保留容量，`reset` 归还普通元素的存储。`at` 和 `at_mut` 返回受容器生命周期约束的引用，越界终止。`as_ptr` 和 `as_mut_ptr` 供原生接口使用，调用者负责遵守指针有效期及读写权限。对 `Copy` 元素，`get` 返回 `Option<T>`，`resize`、`extend_from`、`extend_range` 和 `extend_from_within` 支持批量更新。`Dict<K,V>` 要求 `K: Eq + Hashable`，相等键必须产生相同的哈希。插入等价键保留原键并返回旧值，`get`、`get_mut` 返回可选借用，`remove` 移出值。两种容器均支持消费式 `for in`，提前退出会析构剩余元素。

`Stack<T>` 的 `push` 和 `pop` 按后进先出转移元素，`peek` 和 `peek_mut` 借用栈顶。`Queue<T>` 的同名操作按先进先出执行。`Deque<T>` 用环形缓冲区提供 `push_front`、`push_back`、`pop_front` 和 `pop_back`。队列两端的 `front`、`back` 及其可变版本在空时返回 `None`。`Deque` 支持下标读写及带边界检查的 `at`、`at_mut`。首尾插入的均摊复杂度为常数，移除为常数。三种容器的消费迭代分别按栈顶到栈底或队首到队尾进行。

`Set<T>` 要求 `T: Eq + Hashable`。插入等价键时保留原元素并返回 `false`。`get` 借用实际存储的元素，`take` 移出该元素，`remove` 交付是否移除成功。查重和移除复用哈希表。`is_subset` 与 `is_disjoint` 直接检查集合关系，产生新集合的并集、交集、差集和对称差集还要求 `Clone`。消费迭代按哈希表的遍历顺序交付元素。

`BinaryHeap<T>` 要求 `T: Ord`，按最大堆组织元素。`peek()` 共享借用堆顶，`pop()` 移出最大值。消费式 `for item in heap` 按降序交付元素。`from_vec` 在线性时间内原地建堆，`into_sorted_vec()` 复用原分配并按升序返回向量。用 `tests/stdlib_binary_heap.vyx` 验收堆序、重复值和提前退出时的析构。

`BitSet` 存储非负整数下标。`len()` 返回置位数，`capacity()` 和 `reserve_bits(n)` 以位为单位。`toggle(i)` 返回翻转后的位值。`iter()` 借用集合，`into_iter()` 消费集合，两者都按升序交付下标。并集、交集、差集和对称差集按 64 位字计算。用 `tests/stdlib_bitset.vyx` 验收跨字边界、稀疏下标、迭代和集合运算。

`BTreeMap<K,V>` 和 `BTreeSet<T>` 按 `Ord` 比较键，同序的键保留先插入的对象。查询、插入、删除为 O(log n)。`first()`、`last()` 借用两端，`pop_first()` 和 `pop_last()` 移出两端。`lower_bound(&key)` 查找首个不小于给定键的条目。`range(&lo,&hi)` 按升序遍历左闭右开的范围，起点不小于终点时为空。字典的 `range_mut` 和独占借用迭代只允许改值。集合的元素始终只读。消费迭代按升序移出元素。用 `tests/stdlib_btree.vyx` 验收分裂、再平衡、范围和析构。

数组和 `Vec<T>` 用 `as_slice()`、`as_mut_slice()` 借用整段，用 `slice(start,end)`、`slice_mut(start,end)` 借用半开区间。返回的 `Slice<'a,T>`、`SliceMut<'a,T>` 只借用元素，支持继续切片。下标、`at` 越界时终止，`get` 越界时返回 `None`。`SliceMut` 可用下标赋值、`get_mut`、`at_mut` 和 `for x in &mut view` 改写原元素。对局部切片调用 `sort(&mut view)` 只排序借用范围。用 `tests/stdlib_slices.vyx` 验收。

`Vec`、`Stack`、`Queue`、`Deque`、`Dict`、`Set` 支持借用迭代。`for item in &items` 交付共享引用。对线性容器，`for item in &mut items` 交付可写的独占引用。`Dict` 可用 `for (key, value) in &mut table` 读取键并修改值，共享迭代时两项皆只读。`Set` 的元素在两种借用迭代中都是只读引用。循环持有容器的借用，禁止期间扩容、插入、移除或清空，退出后可继续操作容器。迭代项的借用限于当前步。直接使用借用游标时，当前项结束使用后即可调用下一次 `next()`。

`std.algorithm` 的随机访问算法适用于 `Vec`、`Deque`、定长数组及实现 `RandomAccess` 的自定义类型。`sort` 原地执行内省排序，用三路分区集中等价元素，小区间用插入排序，达到深度上限后用堆排序。已正序或逆序的输入只需线性时间。最坏时间复杂度为 O(n log n)，栈空间为 O(log n)，等价元素的相对次序可变。`sort_by` 等自定义比较版本接收返回负数、零或正数的比较函数。`lower_bound` 和 `upper_bound` 返回有序序列中等价区间的起止位置。`binary_search` 返回第一个匹配的索引，找不到时返回 `None`。`partition_point` 返回单调谓词首次为假的索引。默认比较要求元素实现 `Ord`。

迭代算法接收 `Iterator`，例如 `fold(queue.iter(), 0, add)`。`fold` 使用显式初值，`reduce` 用首元素并在输入为空时返回 `None`。`find`、`position`、`all` 和 `any` 可提前结束。消费式 `map`、`filter` 和 `collect` 交付新的 `Vec`。用 `build.stdlib` 验收包解析、算法和容器的分离编译、回绕扩容、借用检查及析构。

`fields::<T>()` 和 `methods::<T>()` 枚举已登记且对世界可见的成员；可用运行时字符串调用 `find`，用 `borrowField::<T,V>(&object, name)` 按类型取得字段共享引用，或用方法 ID 和 `getType(object).bind(id, &object)` 创建具有明确签名的函数值。元数据由编译器在编译期生成，名称查询和遍历位于 Vyx 标准库。反射 ID 用于当前构建与具体类型。用 `build.stdlib` 验收 SDK 重定位、锁文件、分离编译和容器与反射的联合使用。

## SDK 正则与图像

项目依赖 `std:regex` 后用 `use std.regex;`。可用 `Regex::compile(pattern)` 或 `Regex::compile_with(pattern, options)` 编译。默认使用 PCRE2 的 UTF-8 与 Unicode 字符属性模式。选项可控制大小写、多行、点号匹配换行及字节模式。`find(text)` 返回可选的半开字节区间，`is_match(text)` 搜索，`is_full_match(text)` 要求匹配覆盖整个输入。`captures(text)` 支持按编号和名称返回区间。捕获结果借用正则，区间无需保留输入字符串。模式错误带字节位置，匹配超出 PCRE2 资源限制时返回 `MatchLimit`。

项目依赖 `std:stb_image` 后用 `use std.image;`。`Image::decode(&bytes)` 从拥有型字节向量的借用读入图像，默认得到 RGBA8。也可以请求 Gray8、GrayAlpha8 或 RGB8。`Image::from_pixels(width, height, format, pixels)` 接管逐行紧密排列的像素。`pixels()` 借用像素，`resize(width, height, space)` 返回独立图像并支持 sRGB 与线性颜色空间。`encode(format)` 返回 PNG、JPEG、BMP 或 TGA 字节，JPEG 可指定 1 到 100 的质量值。原生分配与 C 回调生命周期由模块管理。

用 `build.stdlib` 验收 SDK 重定位、PCRE2 和 STB 的目标编译、模块接口与原生链接。

## SDK 数据库与网络

`std:sqlite` 提供数据库连接、带连接借用的预编译语句、拥有型结果行和事务。`std:orm` 用 serde 派生的模型映射单主键表。参考 [SQLite](stdlib/sqlite/README.md) 和 [ORM](stdlib/orm/README.md)，用 `build.database` 验收实际读写、回滚和语句借用诊断。

Windows 和 Linux 上的 `std:network` 提供 TCP、UDP、TLS、HTTP 和 WebSocket。`NetworkLoop` 使用原生线程池分派连接，`runtime/async/scheduler.vyx` 在每个执行线程批量等待套接字。SDK 传入 poll 或 WSAPoll 回调，其他程序无需链接套接字库。更新该运行时时需同时重建 SDK。参考[网络库](stdlib/network/README.md)、[HTTP/2](stdlib/http2/README.md) 和 [gRPC](stdlib/grpc/README.md)。

`build.network` 验收多线程并发、同一线程多路等待、超时和协议互通。完整测试使用 OpenSSL、libcurl、nghttp2 及独立测试对端 websockets、h2、grpcio。Python 只参与测试。CI 安装这些依赖，用本机回环地址和临时测试证书运行。

## SDK 序列化

项目依赖 `std:serde` 后用 `use std.serde;`。`json_decode`、`toml_decode`、`yaml_decode` 和 `ini_decode` 返回拥有型 `Value`。同名的 `*_encode(&value)` 交付 `String`。通过 `get(key)` 查询对象，通过 `at(index)` 查询数组。查询返回与文档寿命关联的借用。用 `as_str()`、`as_i64()`、`as_u64()`、`as_f64()`、`as_bool()` 和 `as_temporal()` 读取标量，用 `Value::array` 和 `Value::object` 从容器构造复合值。错误由 `SerdeError.kind` 分类，可定位的文本语法问题带零基字节位置。

JSON 在 Vyx 里直接绑定 cJSON。整数精确表示到 `i64` 或 `u64` 的范围，浮点使用 `f64`，文本和键保留转义的零字节。TOML 用 tomlc17 解码，数组表可逐项查询，日期时间保留微秒和时区偏移。YAML 用 libyaml 读取采用 1.2 核心标量规则的单文档，映射键为文本，别名展开为拥有型值。循环别名和超出展开上限的文档会返回错误。

CSV 通过 `csv_decode(text, delimiter)` 与 `csv_encode(&table, delimiter)` 读写 `Csv.records`，默认分隔符为逗号，支持双引号字段和字段内换行。INI 的全局键与区段都位于根对象，区段包含文本值。全行注释以 `#` 或 `;` 开头，键和值可用 `=` 或 `:` 分隔。用 `tests/stdlib_serde.vyx` 和 `build.stdlib` 验收解码、往返编码、错误和 SDK 分离编译。

## 编译器命令行

在 `compiler/driver/cli/schema.vyx` 的 `DriverCatalog` 注册子命令、选项、别名、允许值、重复规则、冲突和示例。驱动使用 `std.args` 的 `CliSchema<DriverKey>`，用 `scan` 识别帮助请求，再用 `validate` 检查执行条件。`CliMatches<DriverKey>` 保留实参原始顺序，输出格式、优化产物和链接类型按枚举传递。项目和 Web 后端读取 `parsed_json` 产生的请求。新增选项时在表中提供示例值，用 `driver.options` 验收。

两个 `Vyx.toml` 目标依赖 `std:args`。CMake 自举通过 `compiler/sources.cmake` 注册同一包的 `cli_*.vyx`，由宿主入口提供参数向量。通用解析和文档生成代码只依赖 `std.collections`，以便在编译 `std.io` 前构建驱动。

| 命令 | 结果 |
| --- | --- |
| `vyxc --help`、`vyxc help link`、`vyxc link -h` | 总览或指定子命令的用法 |
| `vyxc help --json`、`vyxc help opt --json` | 全部或单个命令的选项定义，含可直接传给 vyxc 的 `example` 参数数组 |
| `vyxc build --check-args -kj4 --target=one --target two` | 解析并输出 JSON，检查必填项、取值和冲突，跳过文件访问及后端执行 |
| `vyxc completion bash` | 输出补全脚本，也可选择 `zsh`、`fish` 或 `powershell` |
| `vyxc man > vyxc.1`、`vyxc man link` | 输出全部命令或单个命令的 roff 手册页 |

长选项支持 `--emit=llvm` 和 `--emit llvm`。短选项可合并，遇到需要值的选项时取剩余部分或下一个参数，例如 `-cO2` 等价于 `-c -O 2`。`-c` 和 `-S` 分别选择对象文件和汇编。`-o` 与 `--output` 共用一次赋值限制，优化级别等单值选项取最后一次，`-L`、`-l`、`--target` 等列表保留顺序。负数和单独的 `-` 可以作为位置参数。`--` 终止选项解析，`run` 和 `jit` 将其后的参数直接交给程序。`link --driver-command TOOL` 把余下参数原样交给指定工具。

## SDK 命令行参数

在 `[dependencies]` 声明 `args = "std:args"`，把 `"args"` 加入目标的 `deps`。源码中用 `use std.args;` 导入。进入 `main` 后，首次调用 `Args` 的静态方法时从 `std.io.args()` 建立只读快照。后续调用在各模块和线程共享这份存储，不需要初始化或手工释放。

需要类型化解析、帮助、补全或手册时，用 `CliSchema<K>` 注册命令和选项，通过 `Args::parse(&cli)` 读取进程参数，或用 `cli.parse(&words)` 解析自备参数。见 [std.args 使用示例](stdlib/args/README.md)。用 `build.stdlib_cli` 验收独立 SDK 项目和 Shell 补全。

对于只查询单个选项的程序，下列静态方法会按需建立简单索引。

```vyx
module app;
use std.args;

fn main() -> i32 {
    let verbose = Args::has("verbose") || Args::has("-v");
    let output = Args::value("output");
    for input in Args::positionals("--verbose -v") {
        if (verbose) { print("${input}\n"); }
    }
    return match output { case Some(path) => 0, case None => 1 };
}
```

- `count()` 和 `len()` 包含程序名。原始序列用 `all()` 共享借用或用 `iter()` 迭代。`program()` 等价于 `get(0)`，下标越界时 `get(i)` 返回 `None`。
- `has("name")` 匹配 `--name`。带前缀时按完整名称匹配，例如 `has("-v")`。不拆分 `-abc`。`value("name")` 取最后一次出现的值，支持 `--name=value` 和 `--name value`。无值返回 `None`，显式空值 `--name=` 返回 `Some("")`。`values("name")` 按输入顺序迭代所有有值的同名选项。
- `positionals()` 和 `positional(i)` 跳过程序名、选项和对应的值，下标从零开始。选项后紧跟的普通参数默认作为其值。用空格或制表符列出无值开关，例如 `positionals("--verbose -v")` 会把 `-v input.txt` 中的 `input.txt` 保留为位置参数。负数和单个 `-` 视作普通参数，第一个 `--` 终止选项解析，此后所有输入都是位置参数。
- `error()` 成功时返回 `None`。入口尚未收到参数时返回 `Some(ArgsError::NotReady)`，之后进入 `main` 仍可正常加载。解码或系统调用失败时返回 `InvalidUtf8` 或 `System(code)`，不暴露部分参数。用 `tests/stdlib_args.vyx`、`tests/stdlib_args_helper.vyx` 和 `build.stdlib` 验收。

## SDK 输入输出

项目在 `[dependencies]` 中声明 `io = "std:io"`，把 `"io"` 加入目标的 `deps`，源码用 `use std.io;` 导入。错误以 `Result<T, IoError>` 返回，`kind` 给出分类，`code` 保留原生错误码。`File`、`Directory` 和 `Process` 移动其句柄并在析构时回收。写入方可用 `File.close()` 取得关闭错误，标准流包装借用宿主的流。

`File` 的分块读写、逐字节读取、刷新和关闭由 Vyx 直接调用目标 libc。流操作发生错误时读取当前线程的 `errno`，并使用与路径操作相同的原生错误映射。

`read_file` 和 `write_file` 使用 `Vec<u8>`。`read_text` 验证 UTF-8，`write_text` 保留内嵌零字节。`File` 支持分块读取、逐行读取、写入、追加、刷新和定位。逐行读取保留行尾的换行符，到达末尾时返回 `Ok(None)`。`Path` 提供按目标平台解析的路径拼接、父路径、文件名、扩展名和绝对路径判定。目录操作支持枚举、创建、删除和重命名。`metadata` 返回文件类别和大小。`args` 包含程序名，环境变量缺失时 `get_env` 返回 `Ok(None)`。Windows 的路径、环境变量和参数使用宽字符系统接口。

`Process::spawn(program, &arguments)` 将参数逐个传给子进程，调用方可用 `try_wait`、`wait` 或 `await wait_async(process)` 取得退出状态。进程对象析构时回收子进程，仍在运行时会等待。`read_file_async`、`write_file_async`、`read_text_async` 和 `write_text_async` 使用 `std.tasks` 等待系统 I/O 完成，任务拥有路径与缓冲区直到完成。Windows 注册重叠 I/O 的完成事件，Android 使用内核 AIO 和 `eventfd`，其他原生 POSIX 目标用最多四个辅助线程在 `aio_suspend` 上等待。取消在文件分块之间生效。用 `tests/stdlib_io.vyx`、`tests/stdlib_async_files.vyx` 和 `build.stdlib` 验收分离编译、Unicode 路径、二进制与异步文件、环境变量和子进程参数。

`stdlib/io/platform/` 使用项目清单的系统配置选择直接 FFI。`stdlib/io/layout.c` 提供目标头文件中的布局、常量和链接符号。异步文件在释放缓冲区前取消并回收未完成请求。`build.android_async` 同时交叉链接 `std.io` 回归程序，指定 adb 设备时可运行该程序。

`ptr_borrow(p, owner)` 和 `ptr_borrow_mut(p, owner)` 用于容器内部把裸存储投影为借用。调用者须保证指针对齐、已初始化、落在拥有者管理的存储中，且所给权限符合实际别名关系。编译器用拥有者的引用跟踪结果的寿命与独占性。

`ptr_atomic_load(p)`、`ptr_atomic_store(p, value)` 和 `ptr_atomic_compare_exchange(p, expected, desired)` 接受指向 32 位或 64 位整数的裸指针，以顺序一致的原子操作访问。比较交换返回写入是否成功。调用方保证地址在访问期间有效，并按整数的字节宽度对齐。原生函数局部 `static` 的守卫使用这些操作，初始化失败后允许再次尝试。用 `tests/local_statics_threads.c` 验证多个线程争用、失败后重试和结果复用。

## 构建和验证

仓库入口见[从源码构建](docs/build.md)。文档更新后可执行 `ctest --test-dir build --output-on-failure -R '^docs[.]'`。[docs.links](tests/docs_links.py) 按 Git 记录的路径大小写检查本地 Markdown 引用、标题及 SDK 包清单，新文件需先加入 Git 索引。[docs.examples](tests/docs_examples.py) 从 Markdown 提取程序，使用 Stage 2 检查命令表、快速入门、模块接口、DCI、Effect 和标准库示例。需要设备或独立原生库的示例沿用各自的集成测试。

### DCI 验收

Rust 的 trait 调用可用 `python tools/dci/dci.py rust-trait-stub api.dcib --producer lib.rs --function dispatch --module callbacks --output-dir bridge` 生成 Vyx 模块和静态桥接库。对于一个接收 `&dyn Trait` 或 `&mut dyn Trait` 的生产者函数，模块生成带 `context` 和逐方法 `cfn` 字段的回调记录。rustc 为转发到这些回调的具体类型生成真正的 trait 实现，借用在本次生产者调用内有效。方法参数和返回可用 32/64 位整数与浮点数，方法也可返回 `void`。

通过 Converter 导入的 Rust 记录可在 Vyx 中定义固有 `impl` 和 trait `impl`。默认 Rust 布局按 rustc 实测的字段偏移声明。布局及析构由 DCI 契约固定。用 `language.dci_rust_impl` 验证 Rust 和 Vyx 分离编译、字段访问、扩展方法及动态派发。

Rust 生产者可用 `python tools/dci/dci.py adapter --language rust lib.rs --emit-views --native-lib-out producer.a -o api.dcib` 导出切片桥接库。Adapter 量测原生视图的布局，并在 `native_entry` 中记录静态库导出的 C ABI 签名及参数的借用或复制关系。Converter 生成接收 `&[u8; N]` 或 `&mut [u8; N]` 的 Vyx 函数，长度从实参推导。Vyxc 核对桥接签名、参数映射和借用方式。用 `rustc --print=native-static-libs --crate-type=staticlib` 查询最终链接所需的宿主库。底层 `ptr_from_ref(ref)` 得到指向有尺寸对象的裸指针，调用者负责裸指针的有效期和别名规则。

`export "dci" { ... }` 发布块内已闭合的自由函数。函数可以在块内定义，也可在块内声明签名并引用同模块中的定义。`@[dci_export("native_sum")]` 指定契约名称和对应的原生入口。省略属性时，契约使用函数名，链接使用 Vyx 的 Itanium 符号。`vyxc provider.vyx --emit=dcib -o api.dcib` 原生生成 DCIB v1，目标信息由负责对象发射的 Clang 提供。对同一源码使用 `--emit=obj` 得到配套对象。导出检查具体调用和析构路径，外部调用、递归或间接派发会使当前无展开证明失败。

`python tools/dci/dci.py validate --strict api.dcib` 验证契约，`python tools/dci/dci.py convert api.dcib --module foreign -o foreign.vyx` 生成带 `@[dcib_import]` 的声明块。消费者按目标、签名、调用约定、参数传递和控制流事实检查声明。Direct 支持 `i32/u32/i64/u64/f32/f64`、指向这些标量或原生地址的多层裸指针、`rawptr` 和 `void` 返回值。Vyx 导出的裸指针按值复制地址。导入的可空指针形参可声明 `copy`、`borrow` 或 `borrow_mut`，指针返回值可声明 `copy` 或 `borrow`。调用者负责裸地址有效期。消费端拒绝转移所有权、只读指针结果和未支持的指针形状。单独编译的 `.vyi` 保留契约路径。CMake 的 `LINK_LIBRARIES` 接收用于最终链接的原生库或对象。`.dcib` 只在编译期读取。用 `tests/dci_blocks.py` 验收移走契约后的原生执行。

Direct 的按值记录使用全部字段公开、无析构钩子的具体记录，可包含嵌套记录，并保留 packing 与显式对齐。Vyxc 使用本机 C ABI 分类计算布局和传递方式，核对契约中的字段偏移、尺寸、对齐、寄存器和隐藏返回缓冲区。MLIR 负责生成相应调用。可用 `language.dci_records` 检查 C 与 Vyx 双向调用及接口分离编译。

Windows x64 与 Linux x86-64 上，DCI Direct 可从 C++ 自由函数契约绑定带非平凡析构的完整 C++ 值对象，包括带虚表的多继承和菱形虚继承对象。复制形参借用 Vyx 拥有者，移动形参消费拥有者。C++ Adapter 提供完整对象入口、间接参数的 `cleanup` 责任和隐藏参数的实际位置、类型和值。带虚基类的 MSVC x64 对象通过隐藏参数传递 `most_derived`。原生虚调用和基类子对象的清理由 C++ 生产端执行。共享异常 ABI 时，只有完成构造的对象承担析构责任。用 `tests/dci_native_values.py` 验收分离编译、原生构造失败和被调函数抛出时的清理，用 `tests/dci_packed_records.py` 验收嵌套压紧记录。

Adapter、独立校验器和 Converter 通过 `python tools/dci/dci.py` 运行，使用 Python 3.10+ 和 `jsonschema>=4.18`。Converter 根据 ABI 和生命周期事实生成完整的 Vyx 声明。Vyxc 直接解析和生成 DCIB，按相同的契约字段验证签名、存储、借用、析构和异常边界，再生成 MLIR 调用。`source.language` 记录来源。Zig 资源使用契约中的唯一所有权和释放入口，Converter 生成拥有型包装，Vyxc 核对工厂结果与消耗形参及可空性。旧版 Rust 切片和 C++ 非平凡值契约缺少新增的 ABI 事实时，用现有 Adapter 重建契约和配套产物，再用 Converter 更新声明。旧版 Zig 资源契约可直接重新转换声明。

`language.dci_direct` 在 Python 和 DCI 工具路径无效的环境验收原生导入、导出和诊断。`language.dci_multilanguage` 使用原有的 C++、Rust 和 Zig Adapter 生成契约和原生库，修改来源标签后转换及编译，检查 ABI 或生命周期证据与声明发生差异时的诊断，并在移走契约后执行链接产物。

`native-members-v1` 成员清单中的 `move T` 消费原生所有者，`share T` 从 `&T` 取得独立强引用，仅用于 `[shared]`。调用方省略 `out T`。成功值按非 `void` 返回值、各个 `out` 的声明顺序组合，单个结果直接返回。成员位码入口标识参数的所有权方向，改变传参方式时一并重建契约和位码。用 `language.dci_members` 验收原生类、借用与旧契约，用 `language.dci_member_ownership` 验收独立 C++ 对象、源码与接口导入、移后诊断、异常和输出清理。见 [成员清单](tests/dci/ownership.toml) 和 [Vyx 用例](tests/dci/ownership.vyx)。

没有默认构造函数的 `out T` 可由生产端在最终存储的 `std::optional<T>&` 中原地构造。现有 `T&` 或 `T*` 接口可用成员清单的 `out_init` 指定构造表达式。全部结果就绪后只移交所有权指针，支持不可复制且不可移动的类。同一类的普通返回、输出、借用、消费和析构须使用一致的私有存储。正常返回时缺少输出得到 `Err(-5)`，构造或调用抛异常得到 `Err(-3)`。用 `language.dci_member_ownership` 验收 `Parcel` 的零次移动和 `Pinned` 的地址稳定性、乱序构造及异常清理。

原生 `T*` 或 `void*` 接收未初始化存储的接口使用 `out_place`。用 `--placement-source` 列出入口和构造辅助函数的所有翻译单元。Adapter 通过配套 libclang 定位宏展开后的构造表达式，原库各文件分别用同一份 `-ivfsoverlay` 编译。按实际地址和类型匹配输出，构造成功后才登记，失败时逆完成顺序清理。用 `language.dci_member_ownership` 验收指针别名、跨文件模板辅助函数、宏、异常顺序和遗漏插桩的链接诊断。预编译库可显式使用已有完成标志 `flag` 或具备完整回滚保证的 `success`。不得根据内存字节猜测构造状态。见 [DCI 约定](DCI.md#原生指针与-placement-new) 和 [测试原库](tests/dci/placement.cpp)。

`python tools/dci/dci.py class-stub api.dcib --header api.hpp --class Counter --compiler clang++ --module native.model --output-dir build/bridge` 生成拥有型 Vyx 记录、构造入口和生产端桥接对象。最终链接使用配套的 C++ 工具链、桥接对象和生产端实现。虚方法调用及基类接收者调整由生产端 C++ ABI 执行。`--override Counter.read=my_read` 绑定签名匹配的原生回调符号。对于标明所有权移交的指针，`--resource Chunk=recycle` 指定契约中的消费函数。返回空指针得到 `MaybeChunk::None`，返回对象可移动、可传回原生消费者，仍然拥有它的作用域负责释放。验收见 `tests/dci_classes.py`。

同一入口根据 C++ 契约生成 Vyx 运算符方法。例如一元 `operator+` 映射为 `pos`，二元 `operator+` 映射为 `add`，`operator+=` 映射为 `add_assign`。非成员运算符绑定到第一个操作数的拥有型记录。按值返回的对象由其 Vyx 包装记录析构。借出标量引用的运算符需在生产端契约标明 `"return":"borrow","borrow_from":"receiver"`，生成的引用受接收者的借用期约束。用 `tests/dci_operators.py` 验证分离编译、原生重载选择、借用及释放。

只有可变下标或解引用重载时，生成读、写方法并要求独占接收者。C++ 特有运算用 `post_increment`、`logical_and`、`compare_three_way` 等显式方法。标准三路比较保留 `CppOrdering::Unordered`，同时补齐缺少的关系运算。

跨 Vyx 帧传播原生 C++ 异常时，Windows x86-64 选用 `--dci-unwind dci.eh.msvc-cxx.v1`，Linux x86-64 选用 `--dci-unwind dci.eh.itanium-cxx.v1`。参与模块在生成对象、契约与接口时使用相同的选项。Vyx 在展开边上清理已构造的局部值和临时值，再继续传播原异常。通过 `tests/dci_unwind.py` 验证原生捕获、逆序析构、间接调用与接口参与检查。

DCI 记录声明包含完整的字段名、类型、可见性和顺序。记录的借用方法可写在同一个声明体内，并直接引用记录的类型参数。

```vyx
@[dcib_import("math.dcib")]
extern "dci" {
    public math.Pair<T> {
        pub first: T, pub second: T, pub extra: i64, pub last: i64,
        @[dci_open("sum")]
        pub fn total(&self) -> T;
        @[dci_open("math.Pair.set")]
        pub fn update(&mut self, next: T) -> void;
    }
    public math.Boxed<T> { pub value: T }
    @[dci_open("math.twice")]
    pub fn twice<T>(x: T) -> T;
}
```

Vyx 通过 `Pair<T>`、`pair.total()` 和 `pair.update(next)` 使用这些声明。方法可以有自己的类型参数。省略 `dci_open` 时使用同名生产者声明。方法别名可填写生产者成员名或带完整记录路径的名称。记录的本地名与生产者路径不同时，用 `@[dci_open("producer.Pair")]` 指定完整路径。`&self` 和 `&mut self` 沿用普通方法的借用规则。具体记录在导入时核对契约中的完整布局签名。泛型记录按实际类型实参生成布局请求。

用 `vyxc client.vyx --interface math.vyi --emit=dci-requests -o calls.tsv` 从消费端导出单态实例。用 `python tools/dci/dci.py close-functions --requests calls.tsv --lang cpp --provider math.hpp --compiler clang++ --target TRIPLE -o math.o` 生成可链接对象。可重复传入 `--requests`，符号相同的实例合并。Rust 使用 `--lang rust --compiler rustc`，输出静态库，链接时加入 rustc 报告的 native-static-libs。生产编译器核对完整函数签名、约束、字段集合和可复制性，并按依赖顺序验证记录的大小、对齐、字段类型及偏移。借用记录按地址传递。按值传参与返回时，生产端入口通过记录存储读入或写回。开放函数当前支持 i32、u32、i64、u64、f32、f64、已验证的记录及 void 返回值。

Zig 生产端可在生成契约时使用 `--resource acquire=recycle` 声明分配函数与消费指针的释放函数。转换后的 Vyx 工厂返回可移动的拥有者；生产端允许空指针时返回 `Option<Owned_recycle>`。析构运行契约指定的释放入口。`ptr_is_null(p)` 可检查类型指针或 `rawptr`。用 `tests/dci_multilanguage.py` 验收 Zig 页面分配器的成功、空返回与释放次数。

### 反射验收

`Type.of(Counter)`、`Type.of::<Counter>()` 与对具名实例调用 `getType(c)` 得到可跨函数传递的 `TypeInfo<Counter>`。查询具名实例的类型保留其所有权。`abiName()` 返回闭合类型的 Itanium 类型编码。`fieldCount()`、`methodCount()`、`findField(name)` 和 `findMethod(name)` 只查询对当前模块可见且具有 `reflect` 后果的成员。查找失败返回 `-1`。字段索引对应实际布局，方法索引在按可见性过滤前按登记身份排序，同版本的生产者与消费者可交换索引。字段迁移的历史名称与当前名称对应同一个索引。

`t.field("current").borrow(&c)` 借用字段。`t.method("add").bind(&c)` 创建持有接收者借用的函数值。动态名称或索引绑定需要调用方提供函数类型，例如 `let f: fn(i32) -> i32 = t.bind(name, &c);`。动态绑定遇到缺失成员或签名不匹配会陷阱退出。绑定支持借用接收者的固有方法，结果依赖接收者寿命或需要跨环境写回时会诊断。源码模块和接口分离链接的原生验收见 `tests/check_reflection.cmake`。

有 Python 3.8+ 时，CTest 的 `language.combinations` 用 Stage 2 编译并运行四组随机生成的 Vyx 客户程序。每组都检查合法程序的容器状态和一处非法变更的编译诊断。用 `python tests/combinations.py --compiler build/vyxc_stage2 --cases 100 --steps 20` 扩大测试，Windows 传入对应的 exe 路径。失败目录保存两份源码、预期结果和子进程日志。使用同一版本的生成器与容器样例，指定 `--seed N --cases 1 --steps S` 可重放失败种子。用 `--generate-only` 替换 `--compiler PATH` 可单独导出测试源码。

构建需要 MLIR 18 和配套 LLVM 的开发包及工具、宿主 C/C++ 编译器（当前并行工具需要 C++17，冻结的种子需要 C++20）、CMake 3.20+、Ninja、Clang、llvm-ar（或 ar）和宿主链接器。Ubuntu 24.04 可安装 `libmlir-18-dev`、`llvm-18-dev`、`libzstd-dev`、`mlir-18-tools`、`clang-18`。完整历史母本仍可能需要旧版 `libtbb-dev`；新并行库不依赖 oneTBB。Windows 可在 x64 开发者终端构建。SDK 安装在独立目录时，可通过 `MLIR_DIR`、`LLVM_DIR` 和 `TBB_DIR` 指定各 CMake 包位置，`VYX_LLVM_BIN` 指定自举工具目录。

本地 CMake 未传入母本时按阶段清单从源码启动。日常 CI 通过 [seed.sh](.github/ci/seed.sh) 下载对应过渡提交的母本，跳过前面各代的重建。从最早过渡提交自带的 MLIR 快照启动并继续构建后续母本时，在新的构建目录传入 `-DVYX_BOOTSTRAP_FROM_SNAPSHOT=ON`。CMake 将各源文件直接交给母本与后续两代编译器。已有兼容的 Vyx 编译器时，可在新的构建目录指定 `-DVYX_SEED_COMPILER=/absolute/path/to/vyxc`。母本配套的运行库默认位于同一目录的 `vyx_runtime.a`，也可以用 `-DVYX_SEED_RUNTIME=/absolute/path/to/vyx_runtime.a` 指定。构建系统将母本运行库复制到独立的 `boot/` 目录，仅更新宿主所需对象。第一代编译器使用匹配母本的文本 ABI，随后由它生成当前运行库和发布 SDK。安装或移动 SDK 时保留 `stdlib/`，可用 `VYX_STDLIB` 显式选择其路径。

```sh
cmake -S . -B build -G Ninja
cmake --build build
ctest --test-dir build --output-on-failure
```

`vyxc SOURCE` 将 MLIR 写入标准输出，`--emit=mlir|opt-mlir|lowered-mlir|llvm|bc|asm|obj|exe -o PATH` 选择产物。宿主用 Vyx FFI 加载同版 `vyx_mlir`，通过指针和 `cfn` 回调传递类型、属性、SSA 值和基本块。SDK 中的 Vyx 代码直接链接 MLIR 和 LLVM 库，通过它们的 C API 创建模块、运行优化和方言降低，再翻译为 LLVM IR。外部 API 中的按值 C 记录由编译器按目标 ABI 生成适配。DCI 导入使用同一套 MLIR 发射接口，导出从模块中的调用操作读取调用图。Clang 生成目标机器码，并为原生链接选用对应的 CRT 和链接器。迁移或安装 SDK 时可用 `VYX_MLIR_LIBRARY` 指定同版宿主共享库，用 `VYX_RUNTIME` 指定应用运行库。冻结母本和 `runtime/memory.mlir` 的初始降低仍使用 MLIR 命令行工具。

`vyxc link --kind exe app.o support.a -L native -l codec -o app` 将已有对象和库链接为可执行文件。`--kind` 还接受 `static`、`shared` 和 `wasm`。目标设置用 `--triplet`、`--target-cpu` 和 `--sysroot`，可用 `--link-arg` 逐项传入链接器参数。用 `--with-runtime` 链接 SDK 运行库，或用 `--runtime PATH` 指定目标版本。Windows 共享库可用 `--import-lib PATH` 同时生成导入库。`--emit=exe` 也接受 `--link-obj`、`-L`、`-l` 和 `--link-arg`。独立链接先在临时位置生成产物，成功后发布。用 `VYX_AR` 与 `VYX_WASM_LD` 选择归档器和裸 Wasm 链接器。

## 自举验收与种子更新

`vyxc jit SOURCE -- ARG...` 使用 LLVM 的 `lli` 加载当前目标的宿主运行库并执行入口，退出码来自程序。`VYX_LLI` 可指定与工具链配套的 `lli`。`vyxc repl` 可逐行定义函数、常量并求值表达式，`:quit` 退出。`--emit=cpp` 输出可用 Clang++ 编译的目标专用 C++ 翻译单元，其中的文件作用域汇编保留原生 ABI 和符号，编译时须使用相同目标。

项目可用 `kind = "prebuilt"` 配合 `artifact = "lib/name.a"` 将已有的原生库列为具名目标。若库还提供 Vyx 模块，在同一目标下写 `interfaces = ["api/model.vyi"]`。路径相对所属清单，消费者在 `deps` 列出该目标，然后用接口中声明的模块名导入。`-j` 设置并发上限，宿主可用内存不足时，构建任务会等待后再启动子进程。

1. `bootstrap` 目标让当前 `vyxc` 编译整份编译器源码得到第二代，两代再分别编译相同输入，逐字节比较 MLIR 和原生对象。
2. CTest 用两代编译器分别编译并运行原生测试程序，检查输出 `AB` 和退出码 `42`。`bootstrap.vec` 独立检查句柄表增长、自追加、拷贝独立性、裁剪、越界和只读视图。`tests/ownership.vyx` 检查跨函数借用，`tests/generics.vyx` 检查递归实例、推导及拥有型实参。`tests/aggregates.vyx`、`tests/callables.vyx`、`tests/closures.vyx` 检查成员投影、函数间接调用及捕获的生命周期。两代还检查无效程序的诊断及 MLIR 实例数量。
3. 每个已固定 SHA 的母本使用该提交的源码和配套运行库。最早一代可选从冻结 C++ 种子或该提交的 MLIR 快照启动。验收当前源码时，可以用两个独立构建目录分别从 C++ 和最早母本的快照启动；在相同平台和工具链下比较两个目录中的 `stage2.mlir` 和原生对象。新增过渡提交时，按照上文的分支规则固定已验收的源码。
