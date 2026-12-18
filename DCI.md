# DCI（声明式编译器接口）

[首页](README.md) · [项目构建](docs/projects.md) · [语言设计](设计文档.md) · [Effect 与事实语义所有权](Effect.md) · [独立工具链](tools/dci/README.zh-CN.md) · [契约 Schema](tools/dci/schema/dci-1.0.schema.json)

[从 Vyx 发布接口](#2-用-vyx-导出并调用两个函数) · [C++ 开放泛型](#3-用生产端-adapter-接入-c-与开放泛型) · [Rust 与 Cargo](#vyx-项目导入-cargo-库) · [生命周期](#55-生命周期与所有权) · [诊断与回归](#7-排错与回归)

本文说明当前编译器可以消费的 DCI Core 1.0 子集。二进制容器为 DCIB v1。[工具链版本](tools/dci/pyproject.toml)、容器版本和契约版本各自独立。

DCI 让编译器在**编译期**根据生产端提供的事实生成原生调用。`.dcib` 说明“调用哪个符号、怎样传值、谁负责释放、异常能否越界”。链接器仍然需要实现这些符号的对象或库。部署时保留程序依赖的动态库和运行库，使用者无需分发 `.dcib`、Converter 或 Python。

## 1. 先选构建路径

| 需求 | 生成契约或实现 | Vyx 侧 |
| --- | --- | --- |
| 调用已有的 C ABI | 使用库已有的头文件和二进制 | 直接写 `extern "C"` 并链接库即可 |
| 发布 Vyx 接口 | `export "dci"`，分别发射 `.dcib` 和目标文件 | 消费方导入契约，链接同一构建的实现 |
| 调用 C++、Rust、Zig 的已闭合接口 | 独立 Adapter 提取事实，Converter 生成 Vyx 声明 | 编译生成的模块或手写完整声明，链接生产端库 |
| 按使用点实例化外部泛型和记录方法 | 用 `--emit=dci-requests` 收集请求，`close-functions` 交生产端编译 | 声明完整字段及方法，链接闭合后的对象 |
| 用 Vyx 覆写外部虚方法或实现外部 trait 回调 | `class-stub` 或 `rust-trait-stub` 生成生产端实现与 Vyx 接口 | 实现生成的协议，遵守回调和状态寿命 |

### 参与者和产物

- **生产端**拥有外部源码、编译参数、工具链和最终二进制。Vyx 也能充当生产端。
- **Adapter** 从生产端编译器或制品取得目标相关事实。C++ 的重载、模板与类 ABI，Rust 的类型和 trait，Zig 的布局与资源规则，都在生产端解决。
- **Converter** 把已测得的契约投影为 Vyx 模块。允许改本地名字或增加类型安全的包装。它不能凭空补出缺失的布局、释放操作或异常承诺。
- **Consumer** 位于 [compiler/dci](compiler/dci)。Vyxc 直接解码 `.dcib`，将 Vyx 声明与契约配对，检查目标、签名、ABI、所有权和清理要求，经 MIR 和 MLIR 生成调用。消费已有契约的编译过程不启动 Python，不解析生产端源码。
- **Stub** 由匹配的生产端工具链编译，承担真实子类、trait 实现或回调等需要生产端语义的操作。构建脚本显式选择相应工具。普通直接调用无需额外的 C 转发层。

`source.language` 只记录来源。相同的规范化 ABI 和生命周期事实应给出相同的消费结果。编译器按契约中的链接名、目标约定和操作生成代码，不从源语言名推断调用方式。

## 2. 用 Vyx 导出并调用两个函数

下列命令使用 Linux 原生 SDK 和 POSIX shell，`vyxc` 指向已构建的编译器。在同一目录保存三个文件。示例用进程退出码 42 表示结果，最后一行检查这个值。

**`provider.vyx`** 定义两个导出入口。

```vyx
module arithmetic;

export "dci" {
    @[dci_export("arithmetic_add")]
    pub fn add(a: i32, b: i32) -> i32 { return a + b; }
    pub fn base() -> i32 { return 40; }
}
```

**`api.vyx`** 给 `arithmetic_add` 起本地名 `add`，`base` 直接同名导入。

```vyx
module math_api;

@[dcib_import("arithmetic.dcib")]
extern "dci" {
    @[dci_open("arithmetic_add")]
    pub fn add(a: i32, b: i32) -> i32;
    pub fn base() -> i32;
}
```

**`main.vyx`** 只使用普通 Vyx 模块。

```vyx
module app;
use math_api;

fn main() -> i32 {
    return add(base(), 2);
}
```

```sh
vyxc provider.vyx --emit=dcib -o arithmetic.dcib
vyxc provider.vyx --emit=obj -o arithmetic.o
vyxc api.vyx --emit=deps
vyxc api.vyx --emit=vyi -o math_api.vyi
vyxc main.vyx --interface math_api.vyi --link-obj arithmetic.o --emit=exe -o app
rc=0; ./app || rc=$?
test "$rc" = 42
```

`--emit=deps` 会列出 `dci arithmetic.dcib`。`--emit=vyi` 发布可复用的模块接口，导入路径随接口输出位置重写。同一模块也能用 `--module-source api.vyx` 从源码提供。导入端编译时需要能找到契约。完成链接后，即使把契约移走，现有程序仍能运行。重新编译消费方则需要恢复契约。

### 导出与绑定规则

1. `export "dci"` 内可以直接定义函数，也可以写以分号结束的完整签名，引用本模块已有的唯一定义。重名时要匹配参数和返回类型。缺失定义、歧义、重复导出符号、把导入函数再次作为本地定义导出都会失败。
2. 省略 `@[dci_export(...)]` 时用函数名导出。`@[dci_export("arithmetic_add")]` 指定导出名和链接名。也可写 `@[dci_export(symbol="arithmetic_add")]`。`pub` 管理 Vyx 模块可见性，跨语言发布另由 DCI 导出声明控制。
3. `@[dcib_import("路径")]` 贴在 `extern "dci"` 块上。相对路径从声明文件解析。一个块对应一个契约。旧拼写 `@[dci_import(...)]` 仍兼容，同一块不能同时写两种拼法。
4. `@[dci_open("生产端名称")]` 可省略。显式指定时，右侧 Vyx 声明仍须写出完整类型。记录必须写字段名、类型、顺序，方法可与字段同体声明。`public math.Pair<T>;` 缺少记录签名，会在解析阶段失败。
5. `.vyi` 提供声明，`.dcib` 提供外部 ABI 事实，`.o`、静态库或动态库提供实现。若 Converter 生成的模块带有实际函数体，还要编译并链接那些定义。单独发布接口不会自动把实现嵌进去。

### 查看契约与自动生成声明

独立工具使用 Python 3.10+ 和 `jsonschema>=4.18`，Python 3.10 还需要 `tomli`。运行以下工具命令前，先在仓库根目录执行 `export DCI_TOOL="$PWD/tools/dci/dci.py"`，下文在示例目录运行的工具命令都使用这个路径。

```sh
python3 "$DCI_TOOL" validate --strict arithmetic.dcib
python3 "$DCI_TOOL" decode arithmetic.dcib arithmetic.json
python3 "$DCI_TOOL" convert arithmetic.dcib --module generated_api -o generated.vyx
```

这里生成的 `generated.vyx` 提供 `arithmetic_add` 与 `base`，可另行使用。保留手写的 `api.vyx` 时，无需再导入这份生成文件。`convert` 重新生成已有文件时可显式使用 `--force`，手写扩展宜放到另一个源文件。可用 `inspect` 快速查看摘要，`decode` 用于审阅 JSON，`encode` 把诊断表示编码回二进制。Vyxc 的导入输入是 `.dcib`。

## 3. 用生产端 Adapter 接入 C++ 与开放泛型

下面在一个新目录中完成另一个例子。沿用上节的 `DCI_TOOL`，准备与目标匹配的 Clang++。示例分两步。先从公开头提取已编译的 `math::base`，再根据 Vyx 调用点请求 `Pair<int>` 与其方法。两步共享同一份上游声明。

### 3.1 提取普通函数

**`math.hpp`**

```cpp
#pragma once
namespace math {
int base() noexcept;

template<class T> struct Pair {
    T first, second;
    T sum() const { return first + second; }
    void set(T n) { second = n; }
};
template<class T> Pair<T> make(T a, T b) { return {a, b}; }
}
```

**`math.cpp`**

```cpp
#include "math.hpp"
int math::base() noexcept { return 40; }
```

```sh
target=$(clang++ -dumpmachine)
clang++ -std=c++17 -c math.cpp -o math.o
python3 "$DCI_TOOL" adapter --language cpp math.hpp \
    --toolchain clang --compiler clang++ --extractor clang++ \
    --std c++17 --target "$target" --implementation math.cpp \
    --artifact math.o --export-function "math::*" -o math.dcib
python3 "$DCI_TOOL" validate --strict math.dcib
python3 "$DCI_TOOL" convert math.dcib --module native.math -o native.vyx
```

`native.vyx` 中的 `native.math` 模块提供 `base()`。无需给 `math::base` 添加 `extern "C"`、地址变量或额外导出函数。Adapter 解析生产端的真实链接符号。

- `--export-function "math::*"` 枚举显式输入头文件中该命名空间的直接成员，适用于受支持的非内联、非变参、标量值传递自由函数。它不递归导入所有依赖头、模板和类方法。
- 指定 `名称(实参类型,...)` 时，Clang 用给定类型执行重载和模板选择。`--instantiate-out` 可写出选中的显式模板实例化，随后用生产端相同的选项编译该文件并链接。
- `--implementation` 可重复指定。Adapter 在同一配置下核对定义、符号和异常边界。`--artifact` 指向本次构建的原生制品。目标、语言标准、宏、包含目录、异常开关和标准库 ABI 都应与实际构建一致。

### 3.2 在 Vyx 中声明记录和方法

**`pairs.vyx`** 声明开放部分。生产端的 `math::Pair` 在 Vyx 中用 `math.Pair` 标识。方法的 `@[dci_open("sum")]` 相对于外层记录，完整路径也必须指向这个记录。

```vyx
module pairs;

@[dcib_import("math.dcib")]
extern "dci" {
    public math.Pair<T> {
        pub first: T, pub second: T,
        @[dci_open("sum")] pub fn total(&self) -> T;
        @[dci_open("math.Pair.set")] pub fn update(&mut self, next: T) -> void;
    }
    @[dci_open("math.make")]
    pub fn make<T>(a: T, b: T) -> Pair<T>;
}
```

**`pair_app.vyx`**

```vyx
module pair_app;
use pairs;
use native.math;

fn main() -> i32 {
    var pair = make::<i32>(base(), 0);
    pair.update(2);
    return pair.total();
}
```

`base` 来自上一节生成的模块。继续在同一个 shell 中运行以下命令，沿用 `target`。本例选用 Linux 的 libstdc++，其他工具链应链接与生产端一致的 C++ 运行库。

```sh
vyxc pair_app.vyx --module-source pairs.vyx --module-source native.vyx \
    --emit=dci-requests -o calls.tsv
python3 "$DCI_TOOL" close-functions --requests calls.tsv --lang cpp \
    --provider math.hpp --compiler clang++ --target "$target" -o methods.o
vyxc pair_app.vyx --module-source pairs.vyx --module-source native.vyx \
    --link-obj math.o --link-obj methods.o -l stdc++ --emit=exe -o pair_app
rc=0; ./pair_app || rc=$?
test "$rc" = 42
```

`calls.tsv` 中有一条 `@layout` 行，记录本地类型编码、生产端名、实参、大小、对齐和字段偏移。这里包含 `first:i32:0` 与 `second:i32:4`。另三行分别请求 `math.make`、`math.Pair.set` 和 `math.Pair.sum`。借用方向来自 `&self` 和 `&mut self`，不可通过共享借用调用 `update`。

### 3.3 谁完成实例化

Vyxc 只做 Vyx 侧类型推导、单态实例选择和请求收集。`.dcib` 描述已经确定的 ABI 事实，`--emit=dci-requests` 记录本次用到的具体实参、参数、结果、目标符号和布局。`close-functions` 让生产端编译器检查约束、选择重载、实例化并核对实际布局。请求清单不能单独证明某个外部模板成立。拒绝实例化或布局对不上时，修正绑定或生产端配置，再重新生成调用对象。

- 多个模块可分别生成清单，在同一次 `close-functions` 调用中重复传 `--requests`。同一请求可去重。嵌套记录需要完整的布局依赖。
- C++ 支持类型参数包，包括零参数实例。Rust 路径使用 `--lang rust` 和 rustc。具体入口见 [开放泛型用例](tests/dci_open_functions.py)。
- Vyx 自己的 `@[repr(C)]` 结构体可充当开放泛型的实参，也可作为另一个泛型记录的字段。允许定宽标量、`isize`、`usize`、`rawptr`、正长度定长数组和符合相同约束的嵌套记录。必须有字段、无借用和拥有型成员且可平凡析构。
- 按值输入、返回与借用分别检查。借用要求内存表示能直接共享。生产端复核大小、对齐和字段偏移。`repr(C)` 只约束表示，不能证明复制、所有权转移和销毁合法。

### 3.4 标准库实战

[`std:logger`](stdlib/logger/README.md) 用 [Vyx 构建钩子](stdlib/logger/build/prepare.vyx) 调用[生产端构建脚本](stdlib/logger/build/CMakeLists.txt)。项目声明依赖后，`vyxc build` 自动完成以下操作。

1. 准备固定版本 spdlog v1.15.3，校验源码包 SHA-256，按当前目标构建静态库。离线时可设置 `VYX_SPDLOG_ARCHIVE`。
2. 从公开头选择 `spdlog::*` 与 `spdlog::log(spdlog::level::level_enum,spdlog::string_view_t)`。Adapter 让 Clang 确定具体重载，生成的 `instances.cpp` 只放必要的头文件和显式模板实例化。
3. 检查定义并输出目标平台的 `spdlog.dcib`，将随包发布的 [std.logger.native 声明](stdlib/logger/native/bindings.vyx) 原样复制到契约旁。构建过程不调用 Converter。Vyxc 核对只读字符串视图，以 `&str` 借用数据地址与字节长度。子串、花括号和内嵌零字节均保留。
4. 编译并链接静态库与模板实例。使用者通过 `use std.logger;` 调用。该包目前验收的是 Windows x86-64 MSVC 与 Linux x86-64 本机构建，交叉构建会报错。

### 原生类和成员

[`std:cacao`](stdlib/cacao/README.md) 使用 C++ Adapter 的 [`--member-api`](tools/dci/README.zh-CN.md#原生类和成员) 读取原始头文件。[设备清单](stdlib/cacao/build/device.toml) 中的 `Instance::Create` 是静态方法，`Adapter.QueryLimits` 调用原始虚方法。[固化的绑定](stdlib/cacao/native/bindings.vyx) 保存带接收者、参数、返回值和析构声明的 `extern "dci"` 块。`std.cacao.native` 通过契约接收拥有型的 `NativeLimits`。公开的 [std.cacao](stdlib/cacao/api/adapter.vyx) 用普通 Vyx 记录表示查询结果，调用方可以写 `let limits = adapter.QueryLimits()?;` 并读取 `limits.maxBufferSize`。平台与扩展 SDK 在构建时选择对应的[成员清单](stdlib/cacao/build/api)和[类型定义](stdlib/cacao/api/platform)。

在 `extern "dci"` 中可以用 `@[dci_feature("opengl")] { ... }` 选择整组类型或类内的成员。生产端通过 `--member-feature opengl=on` 或 `--member-feature opengl=off` 将布尔值写到 `member_code.features`。只有显式关闭才能跳过声明。未声明的特性名、非布尔值和启用组内不兼容的签名都会产生编译错误。`--emit=ast` 与 `--emit=deps` 可以在构建契约前读取源码，发布的 `.vyi` 只包含当前目标已选用的声明。

`native-members-v1` 在 `exports.classes` 记录原生类型、尺寸、对齐、成员签名和生命周期。每个类有唯一的无异常析构操作。共享指针、STL 值和描述符都保存在地址稳定的原生存储中。Vyx 的私有存储槽随所有者移动，不能由用户读写。类参数可以借用、移交所有权、增加强引用或作为输出。返回的类值独立拥有。类名在同一导入块内解析。原生异常返回 `Err(-3)`，空共享指针返回 `Err(-4)`。

生产端使用 Clang 在原始头文件上下文中编译选中的表达式。契约的 `member_code` 指定相邻 LLVM 位码文件和校验值。Vyxc 读取契约并检查目标、签名和所有权，MLIR 翻译后由目标 Clang 将表达式展开至调用点。即使在 `-O0` 下，仍有未展开入口也会停止编译。最终程序链接上游库及其依赖，运行时无需契约、位码或 Python。C++ 原生成员支持 x86-64 Windows MSVC、x86-64 Linux 和 Android ARM64。交叉编译时，以目标三元组确定对象格式和 ABI，Android 使用 NDK Clang 产生的 ELF 目标位码。生产端和消费端需要兼容的 LLVM 位码、C++ ABI 和运行库。用 `language.dci_members` 检查独立编译的 C++ 实现，用 `build.cacao` 检查归档符号和实际 GPU 操作。

这里的依赖获取、CMake 调用和工具定位属于包自己的构建钩子。`VYX_PYTHON` 和 `VYX_DCI_TOOL` 可为该钩子选择外部工具。普通 `extern "dci"` 导入不会自动下载源码或重新运行 Adapter。

## 4. 原生对象、运算符与反向调用

对于普通记录，可在 Vyx 一侧写 `impl`，包括来自 Rust 的实测记录。Converter 也会把生产端已测量的关联函数、`&self`、`&mut self` 和按值 `self` 方法写入记录内。调用 `Reading::new(...)`、`r.advance(...)` 和 `r.into_total()` 可直接链接 rustc 的原生符号。

当契约里的 `abi.physical` 为 `llvm-ccc-v1`，源语言的调用约定保留在 `calling_convention`。Adapter 对照实际 LLVM 函数核验接收者、参数和结果的传递方式。Vyxc 检查语义签名和布局，按寄存器拆分、间接参数或隐藏返回槽生成 MLIR。借用实参保留共享和独占权限。普通直接调用使用 `panic=abort`，不允许跨边界展开。

对字段公开且可平凡析构的 Rust 记录，Adapter 让 rustc 检查具体类型是否实现 `Copy`。实现时，按值传参后可以继续使用原变量。没有实现时，契约写入 `copy_semantics = "forbidden"`，按值传参和 `self` 调用会移动原值。Vyxc 在聚合字段、借用和泛型的 `Copy` 约束中遵守同一规则，移动不引入额外析构。

Rust 符号包含编译器生成的哈希。独立构建时请使用相同的 rustc、目标、crate 名、版本与编译选项。优化后须保留要导出的函数。见 [Rust 记录及原生调用测试](tests/dci_rust_impl.py) 中两侧一致的 `-Copt-level=2 -Clink-dead-code`。也可以给 Adapter 传 `--native-lib-out` 同时产出静态库。

### Rust 所有者

当公开接口包含具有显式 `Drop` 的记录、私有字段记录、元组结构体、`Box<T>`、`Arc<T>` 或 `&mut MaybeUninit<T>`，Rust Adapter 在 x86-64 Windows MSVC 和 Linux 目标为该次导入选择 `native-members-v1`。它解析具体的 `type` 别名和 `use ... as ...` 引入的类型名。私有字段保留在生产端，Vyx 调用公开方法访问。该路径使用标准库、`panic=unwind` 和能读取 rustc 所用 LLVM IR 的 Clang。Adapter 使用独立的 Rust crate 编译调用表达式。编译 Vyx 时内联这些表达式，运行时只需链接生产端静态库和 rustc 列出的系统库。生产端无需手写导出函数。

可通过 `--native-lib-out owners.a` 构建生产端，也可用 `rustc --crate-name owners --crate-type=rlib,staticlib -Cpanic=unwind --edition=2021 provider.rs` 独立编译，再向 Adapter 传 `--provider-rlib libowners.rlib` 并链接对应的静态库。契约中的自由函数和成员函数均返回 `Result<成功值,i32>`，panic 对应 `Err(-3)`。Rust 的析构函数必须保证不发生 panic。

记录和 `Box<T>` 按值交付时消耗 Vyx 所有者，`&self`、`&mut self` 保留借用权限。接收 `Arc<T>` 的操作在 Vyx 接受共享借用，调用前克隆一份强引用交给 Rust。接收 `&Arc<T>` 时直接借用。用 `a.retain()?` 可在 Vyx 显式持有第二份强引用。示例见 [Rust 库](tests/dci/ownership.rs) 和 [Vyx 调用方](tests/dci/rust_ownership.vyx)。

### Rust 原地输出与 panic

`&mut MaybeUninit<T>` 对应 `out`。Vyx 不传入初值。成功值先放原非空返回值，再按声明顺序放输出。只有一项时直接返回该项。原生记录在最终分配中构造，整个调用成功后才移交所有权。下例在 Rust 中按第三、第一、第二的顺序写入，在 Vyx 中按声明顺序接收。

```vyx
let (result, first, second, third) = Token::build(5)?;
let item = one()?;
```

生产端对每个输出完整写入一次 `T`，可以用 `slot.write(value)` 或 `unsafe { slot.as_mut_ptr().write(value) }`。取得指针本身不会登记构造。允许宏、指针别名和跨 crate 的辅助函数，也可以通过 `std::thread::scope` 将不同的输出交给工作线程。工作线程须遵守 Rust 的 `Send` 和独占借用规则，在调用正常返回或展开离开前结束对输出的访问。禁止后台线程留存输出地址、分字段拼装、直接赋值、重复初始化或移走已写入的值。

同一契约的所有写入点共享按输出地址索引的登记表。写入成功时记录完成序号，并发写入按取得序号的先后排序。panic 传播到调用边界时返回 `Err(-3)`，正常返回但漏写时返回 `Err(-5)`。两种情况都会先撤销本次调用的全部登记，再按完成序号从大到小析构已写入的对象。例如依次写入第三项和第一项后 panic，只析构第一项和第三项。成功时所有权交给 Vyx，返回元组的顺序仍以声明为准。

Adapter 自动构建时使用 `--native-lib-out` 指定带写入跟踪的静态库，默认与契约同目录同名，后缀为 `.a`。独立编译时保留同一次 rustc 构建的 rlib、静态库和 LLVM IR，三者放在一起。以下命令从仓库根目录运行，目标与当前 rustc 宿主一致。

```sh
rustc tests/dci/rust_outputs.rs --crate-name outputs --edition=2021 --crate-type=rlib,staticlib --emit=llvm-ir,link -Cpanic=unwind -Ccodegen-units=1 -Copt-level=0 -Cno-prepopulate-passes
python tools/dci/dci.py adapter --language rust tests/dci/rust_outputs.rs --namespace outputs --provider-rlib liboutputs.rlib --native-lib-out observed.a -o outputs.dcib
python tools/dci/dci.py convert outputs.dcib --module test.outputs -o outputs.vyx
```

#### Vyx 项目导入 Cargo 库

项目可在 `Vyx.toml` 中指定 Cargo 清单和要导入的库包。目标按 `deps` 选择依赖，Vyx 源码按 `module` 导入。下面的目标可写 `use native.math;`。

```toml
[dependencies.math]
cargo = "rust/Cargo.toml"
package = "my-api"
module = "native.math"
features = ["fast"]
default-features = false
items = ["add"]

[targets.app]
sources = ["src/main.vyx"]
deps = ["math"]
```

这段配置需合并到已有 `[project]` 的清单中。首次构建前准备好 Rust 工具链、Clang、Python 与 DCI 工具。项目构建器使用 [cargo.cmake](cmake/project/cargo.cmake) 管理原生制品。依赖表中的 `offline = true` 只限制 Cargo 的联网解析。`vyxc resolve --update` 管理 Vyx 自己的包版本。

已有有效的锁文件后运行 `vyxc build --locked`，Rust Adapter 使用 Cargo.lock 和目标平台解析依赖，生成 `api.dcib`、配套的 `native.a` 及契约需要的位码。Converter 从契约生成 `bindings.vyx`。Vyxc 将声明作为普通模块编译，最终链接静态库以及 rustc 报告的系统库。运行程序无需 Cargo、Python 或契约文件。

Adapter 的 `--cargo-build-info PATH` 将输入文件、相关环境变量名称、位码文件名和原生链接要求写入独立 JSON。该文件与同目录下的 `cargo-target/` 属于构建缓存。声明 Cargo 依赖的项目自动传入这个选项。同一配置下未变的依赖直接复用，缺少产物或输入变化会重新提取。自定义 `build.rs` 应通过 `cargo:rerun-if-changed` 和 `cargo:rerun-if-env-changed` 标记它读取的文件和环境变量。参见 [项目增量构建与 Cargo 依赖](AGENTS.md#项目增量构建与-cargo-依赖) 和 [双平台验收](tests/project_cargo.py)。

#### Cargo 自动发现输出依赖

对 Cargo 项目，直接向 Rust Adapter 传入 `Cargo.toml` 或 `--manifest-path <路径>`。工作区用 `--package` 选择库包，支持包名和完整 Cargo 包 ID。下面的命令为工作区中的 `my-api` 生成契约、配套静态库和 Vyx 声明。

```sh
python tools/dci/dci.py adapter --language rust --manifest-path Cargo.toml --package my-api --target x86_64-pc-windows-msvc --locked --native-lib-out observed.a --debug-json api.json -o api.dcib
python tools/dci/dci.py convert api.dcib --module foreign.api -o api.vyx
```

Linux x86-64 使用 `--target x86_64-unknown-linux-gnu`。可以用 `--features`、`--no-default-features` 和 `--offline` 控制依赖解析。Adapter 从选定包沿普通依赖边遍历直接和间接依赖，再与目标平台实际构建的 rlib 及最终链接的对象核对。包重命名和多个同名库通过 Cargo 包 ID 和编译单元区分。只用于构建、开发或宿主过程宏的依赖不会加入输出跟踪。

Adapter 在自己的构建目录中复用 Cargo 选定的 rustc 参数、工作目录和构建脚本环境，生成内联前的 IR，给含有写入点的对象加入跟踪。无需逐个传 `--helper-rlib`。在 `api.json` 的 `source.cargo.output_writers` 中可检查实际跟踪的依赖包 ID、库名和写入函数定义数。运行时仍只链接配套静态库和系统库。

#### 独立 rustc 构建

在 Cargo 之外独立编译时，对实际执行写入的每个辅助 crate 追加一次 `--helper-rlib`。将 `libwriter.rlib` 与同次生成的 `writer.ll` 放在一起。主 crate 与辅助 crate 要使用相同的 rustc 和目标，均保留内联前的 IR。辅助 crate 中的公开载荷类型可以直接出现在输出签名里。以下示例还用 Rust 线程并发调用 Vyx 的测试入口 `check_outputs`。

```sh
rustc tests/dci/rust_output_helper.rs --crate-name writer --edition=2021 --crate-type=rlib --emit=llvm-ir,link -Cpanic=unwind -Ccodegen-units=1 -Copt-level=0 -Cno-prepopulate-passes
rustc tests/dci/rust_parallel_outputs.rs --crate-name parallel --edition=2021 --crate-type=rlib,staticlib --extern writer=libwriter.rlib --emit=llvm-ir,link -Cpanic=unwind -Ccodegen-units=1 -Copt-level=0 -Cno-prepopulate-passes
python tools/dci/dci.py adapter --language rust tests/dci/rust_parallel_outputs.rs --namespace parallel --provider-rlib libparallel.rlib --helper-rlib libwriter.rlib --native-lib-out parallel-observed.a -o parallel.dcib
python tools/dci/dci.py convert parallel.dcib --module test.parallel -o parallel.vyx
```

链接 `--native-lib-out` 生成的静态库。Adapter 使用 Clang 和 `llvm-ar` 替换其中有写入点的代码生成单元，加入同一份 Rust 登记表，保留原始源码、IR、rlib 和静态库。误链接未跟踪的库将缺少契约配对符号 `__dci_register_*`。用 [独立编译和回滚测试](tests/dci_rust_outputs.py) 验收，Windows 下追加 `--wsl` 可交叉编译 Linux x86-64 产物并在 WSL 中链接运行。

| 生产端机制 | 构建入口与公开接口 | 约束 |
| --- | --- | --- |
| C++ 对象与虚方法 | `class-stub` 配合 `--class Dual --virtual Dual.value --virtual Dual.bump`，生成 `DualOverrides` 和 `override_Dual_with` | 需要可访问的构造和虚析构，按契约选择可覆写的签名，必须实现所有要求的方法 |
| C++ 固定入口覆写 | `--override Meter.value=vyx_callback` | 指向已导出的匹配符号，由生产端编译真实子类 |
| C++ 运算符 | 由生产端工具把已测量的算术、一元、位、复合赋值、比较和下标操作映射到 Vyx 方法 | 接收者的可变性、返回值与实际签名必须能表达，不能按符号名猜测可写下标 |
| Rust trait 对象 | `rust-trait-stub` 选择参数含 `&dyn Trait` 或 `&mut dyn Trait` 的函数，如 `--function dispatch` | 生成 Vyx 协议及 `dispatch_with`，用 `impl Trait for State` 或 `class State : Trait` 实现，原生侧由 rustc 编译 |
| Rust 借用视图、Zig 资源 | `adapter --language rust` 的 `--emit-views`，`adapter --language zig` 的 `--resource acquire=recycle` | 共享与独占访问分别验证，资源释放使用生产端提供的配对操作 |

C++ 的带状态覆写通过工厂移交 Vyx 状态。成功后由原生对象管理，销毁基类句柄时释放状态。构造失败返回 `None` 并回收状态。同一实例的回调须串行。Rust 的上述 trait Stub 只在调用期间借用 Vyx 对象，不得把回调环境保存到借用结束以后。

Vyx 自身的 `class` 仍按 `struct`、`impl` 与 trait 组合处理。外部对象的继承、虚表和接收者调整属于生产端对象模型。某个操作可直接调用，不代表对应类型的所有构造、逆向覆写、虚继承、协变返回或运行时转型都可用。

完整的生产端命令、生成物列表、链接与反例见 [C++ 类](tests/dci_classes.py)、[运算符](tests/dci_operators.py)、[Rust 记录扩展](tests/dci_rust_impl.py)和 [Rust、Zig 联合测试](tests/dci_multilanguage.py)。

## 5. 契约模型与实现边界

### 5.1 事实充分性

对实体 `e`、操作 `o` 和目标 `T`，令 `R` 为执行操作所需的事实，`K_C` 为消费端在当前有效范围内验证过的事实。允许操作的必要条件为

```text
R(e, o, T) ⊆ K_C(e)
```

例如两个结构体大小相同，只能证明大小这一项。按值调用还需要字段布局、寄存器或栈传递、接收者、所有权、临时量清理与控制流等事实。Adapter 能提取一个属性、Schema 能表达它、Converter 能生成声明、Consumer 能执行它是四件需要分别验收的事。

下文中的“必须”描述协议约束。标为“当前”的内容说明仓库实现。完整逻辑字段见 [DCI 1.0 Schema](tools/dci/schema/dci-1.0.schema.json) 与[独立校验器](tools/dci/dci_validate.py)。校验器通过后，Vyxc 仍会按具体使用点检查自己的支持范围。

### 5.2 DCIB 容器与目标身份

[编译器读取器](compiler/dci/reader.vyx)、[写入器](compiler/dci/binary.vyx)和[独立编解码器](tools/dci/dcib.py)共享下列格式。固定头 20 字节，多字节数字按小端排列。目标程序的端序另存于契约。

| 字节偏移 | 字段 | v1 约束 |
| --- | --- | --- |
| 0 | 4 字节魔数 | ASCII `DCIB` |
| 4 | `u16` 版本 | `1` |
| 6 | `u16` 标志 | `0` |
| 8 | `u64` 载荷长度 | 等于文件字节数减 20 |
| 16 | `u32` 校验值 | 载荷的 CRC-32 |

载荷按标签编码空值、布尔、带符号与无符号 64 位整数、有限浮点、UTF-8 字符串、数组和映射。映射键为严格递增的 UTF-8 字节串。Vyxc 拒绝截断、尾随数据、重复或乱序的键、未知标签、无效文本、非有限浮点和超过 128 层的嵌套。整数 ABI 字段必须可精确表示，不可用布尔或小数代替。CRC 检测内容损坏，不能认证制品来源。

| 逻辑字段 | 当前直接消费条件 |
| --- | --- |
| `dci`、`kind` | `"1.0"`、`"abi"` |
| `profile.consumer_modes` | 包含 `"direct"`。需要 Stub 的能力先由生产端落实为可调用的实现 |
| `target` | 校验规范化目标三元组、架构、指针位宽、端序，以及给出的对象格式、ABI 家族与 ABI |
| `exports.layouts`、`exports.symbols` | 都是数组。用到的记录和调用必须有能唯一匹配的描述 |
| `control_flow` | 默认禁止传播。共享展开必须由契约和编译选项共同启用 |
| `obligations` | 当前直接消费拒绝非空义务图及 `profile.obligation_mode = "required"`。独立工具支持的图验证不能替代这一检查 |

构建系统要保证契约和最终链接制品来自匹配的构建。缓存键应覆盖源文件与头文件、工具链版本、目标、宏、标准库 ABI、packing、异常选项、Profile、导出选择和制品身份。生产端提供的摘要、构建 ID 和依赖应随制品保留。Vyxc 的签名核对无法证明任意传给 `--link-obj` 的文件就是被测量的那一份。

### 5.3 符号与调用帧

一个调用需要逻辑身份、参数和结果、最终 `link_name`、可见性、链接属性、调用约定及完整的物理传递方案。生产端负责解决重载、别名与名称修饰。Vyx 自身符号使用 Itanium 编码，外部符号按契约原样链接。多个候选不可按数组顺序任选其一。相同链接身份下冲突的调用约定、参数、返回、生命周期或异常策略必须在生成或验证时解决。

当前普通自由函数路径要求公开、外部链接、固定签名，使用 `c`、`cdecl` 或目标匹配的 `win64`、`sysv64`、`aapcs64` 等受支持约定。普通路径不接受额外接收者、非零 `this` 调整或任意隐藏参数。源级按值与物理传递分开处理。

| 物理方式 | 应核对的事实 |
| --- | --- |
| `direct` | 标量类型、大小及需要的 `signext`、`zeroext` 等属性 |
| `coerce` | 聚合类型、尺寸、承载类型或寄存器信息 |
| `split` | 分片数、承载类型、各片偏移与目标计算结果 |
| `indirect`、`byval` | 临时存储大小和对齐、地址传递与按值属性 |
| `sret` | 返回存储、隐藏地址及其调用位置 |
| `ignore` | 只用于允许忽略的结果等明确情形 |

`abi.parameters` 应覆盖每一个源参数，索引要与源声明一致，隐藏参数单独处理。尺寸、偏移、寄存器和对齐必须相容，对齐须为正的二次幂。声明端和调用点使用同一套核验结果。无法表达的参数帧、变参或 ABI 属性不能静默退化为普通调用。详见 [ABI 事实核验](compiler/dci/abi_facts.vyx)和[目标分类](compiler/codegen/c_abi_layout.vyx)。

### 5.4 类型、表示与借用

**普通直接签名**支持 `bool`、`i8/i16/i32/i64`、`u8/u16/u32/u64`、`f32/f64`、`rawptr`、契约匹配的类型化指针、按值记录和 `void` 结果。`void *` 写作 `rawptr`。指向外部记录的指针需要对应的资源契约。任意 Vyx `String`、闭包、`i128` 或 `u128` 都不能直接当作这个集合中的 ABI 标量。

**按值记录**需要具体、非空的具名结构体，字段公开，允许的嵌套记录递归检查。直接路径核对 POD、平凡析构、大小、对齐、字段类型、顺序、名字、偏移和访问条件。生产端有 packing 时必须复现相同布局。普通按值记录不接受基类、虚表、位域或只读字段。带资源对象使用独立的生命周期调用方案。

**借用视图**需要核对数据地址、元素类型、长度类型、两个字段的次序与对齐、引用形式和借用方向。Converter 可将满足条件的只读字节视图包装成 `&str` 入口，按字节长度传递，保持原分配的寿命。`@[dci_native(...)]` 是生成绑定所用的物理入口描述，编译器仍会复核契约。不能用它跳过验证或把任意外部指针当作有效的 UTF-8 借用。

跨平台复用声明时，可写 `@[dci_native("布局与生命周期描述")]`。Vyxc 用声明名或 `@[dci_open("导入名")]` 在契约中查找唯一同名自由函数，从中读取本目标的链接符号。找不到或有多个同名候选都会报错。需要指定某个重载时，用 `@[dci_native("链接名", "布局与生命周期描述")]` 精确匹配链接名。两种写法都校验物理签名、调用约定和生命周期。

### 5.5 生命周期与所有权

三组事实必须一同成立。

1. 类型级 `lifecycle` 描述复制、移动、销毁、移后状态和分配域。稳定表示或同样的字节数不能推出可以按位复制。
2. 操作级事实把构造、复制、移动、赋值、销毁、`retain`、`release` 等能力关联到可执行的符号、派发槽或受支持的内在操作。未声明的能力不可用。每个必需操作必须能唯一解析。
3. 调用级 `ownership` 描述本次参数或返回值的所有权。自由函数和成员方法按传递方向共用 [DCI schema](tools/dci/schema/dci-1.0.schema.json) 中的定义。

| 位置 | 共用定义 | 规范取值 |
| --- | --- | --- |
| `params[].ownership` | `parameterOwnership` | `borrow`、`borrow_mut`、`copy`、`move`、`share`、`out` |
| `return.ownership` | `returnOwnership` | `borrow`、`copy`、`move`、`share`、`owned` |

具体 ABI 配置决定可以执行的操作。`native-members-v1` 的接收者为 `static`、`borrow` 或 `borrow_mut`。类返回值使用 `owned`，由调用方负责析构。旧契约的 `own` 仅在类返回值上兼容。标量和 `void` 结果使用 `copy`。

| 成员清单中的形参 | 契约方向 | Vyx 实参和行为 |
| --- | --- | --- |
| `x:i32` | `copy` | 复制标量。 |
| `x:T` 或 `x:&T`，其中 T 是原生类 | `borrow` | `&x` 共享借用至调用结束。 |
| `x:&mut T` | `borrow_mut` | `&mut x` 独占借用已有对象。 |
| `x:move T` | `move` | 传入 `x` 并消费。进入原生调用后，即使返回错误也不会恢复所有权。 |
| `x:share T` | `share` | 传入 `&x`，生产端取得独立强引用。限 `[shared]` 类型。 |
| `x:out T` | `out` | 调用方省略该参数。生产端在最终地址构造对象，支持没有默认构造函数且既不可复制也不可移动的类。 |

例如 [测试清单](tests/dci/ownership.toml) 中的 `Host.Split` 在原生参数之间穿插了三个输出。

```toml
"Host.Split(dst:out Ticket, item:move Ticket, code:out i32, peer:share Host, sibling:out Host, mode:i32) -> Ticket" = ""
```

```vyx
let (returned, extra, code, sibling) = host.Split(ticket, &peer, 0)?;
```

Converter 生成 `Result<(Ticket,Ticket,i32,Host),i32>`。非 `void` 原返回值排在首位，随后是按声明顺序排列的 `out`。只有一个成功值时直接得到该值，没有成功值时得到 `()`。上例中的 `ticket` 已移走，`peer` 仍可使用。

生产端先接管所有 `move` 参数，再为每个输出准备存储。发生异常或共享对象输出为空时，原生端清理全部未交付的值。调用成功后一次性交付所有输出。对已有对象的写入和其他原生副作用不回滚。带转移参数的成员将所有权顺序编码在位码入口名中，校验器与 Vyxc 都会核对，避免将已编译的借用入口重新标为消费入口。更新清单后应同时重建契约和位码。

#### 原地构造与不可移动的输出

对于没有默认构造函数的 `T`，Clang Adapter 在最终存储中准备空的 `std::optional<T>`，以引用传给 C++ 方法。方法调用 `emplace(...)` 原地构造输出。成功时只移交各自的所有权指针。Vyx 移动所有者、借用对象以及作用域结束时析构，原生对象始终留在构造地址。已有的可移动类型也省去了移交时的移动构造。

例如 [C++ 测试](tests/dci/ownership.cpp) 中的 `Pinned` 删除了默认构造、复制和移动操作。`Pin` 返回一个 `Pinned`，另有三个同类型输出。方法可以按任意顺序构造输出，Vyx 仍按声明顺序接收。

```toml
"Host::Pin(first:out Pinned, second:out Pinned, third:out Pinned, mode:i32) -> Pinned" = ""
```

```vyx
let (original, a, b, c) = Host::Pin(0)?;
```

如果现有 C++ 方法需要已构造的 `T&` 或 `T*`，在成员清单的 `out_init` 中按参数名写构造或工厂表达式。对于不可移动类型，表达式应产生同类型纯右值，C++ 可以直接在最终地址完成初始化。`expr` 可选，省略时直接调用同名方法。下面的调用在 Vyx 侧仍只传入 `n`。

```toml
"Host::Init(item:out Pinned, n:i32)" = { out_init = { item = "test::Pinned(n)" } }
"Host::Seed(first:out Parcel, second:out Parcel, n:i32)" = { expr = "test::Host::Seed(first,&second,n)", out_init = { first = "test::Parcel(n)", second = "test::Parcel(21 - n)" } }
```

构造或原生调用抛异常返回 `Err(-3)`。空共享指针返回 `Err(-4)`。C++ 正常返回时仍有空的可选输出则返回 `Err(-5)`。失败时原生端分别检查每个输出，仅析构已完成构造的对象，同时回收已完成的普通返回值。Vyx 只接收完整的成功值或错误码，契约中无需暴露 `std::optional` 的布局。已有项目重新提取 `.dcib` 和配套位码并重新编译消费端即可使用原地交付。

#### 原生指针与 placement new

原库接收未初始化的 `T*` 或 `void*` 时，使用 `out_place` 指定哪些 `[values]` 类输出需要裸存储。每个输出都有独立的、按 `alignof(T)` 对齐的最终地址。即使类型有默认构造函数，Adapter 也跳过预构造。原生方法每个位置最多构造一次。需要写入已有对象的指针接口仍使用普通 `out` 或 `out_init`。

[原生方法](tests/dci/placement.cpp) 的签名为 `int Host::Place(Pinned* first, void* second, Pinned* third, int mode)`。正常路径先通过指针别名构造 third，再通过[独立编译的辅助函数](tests/dci/placement_helper.cpp)构造 second，最后用[头文件中的宏](tests/dci/placement_detail.hpp)构造 first。以下清单选择自动跟踪，Vyx 始终按声明顺序接收结果。

```toml
"Host::Place(first:out Pinned, second:out Pinned, third:out Pinned, mode:i32) -> i32" = { out_place = ["first", "second", "third"] }
```

```vyx
let (code, first, second, third) = Host::Place(0)?;
```

在仓库根目录使用 Clang 和同一工具链的 libclang 提取契约。用 `--placement-source` 列出入口及执行构造的所有翻译单元，头文件随所属翻译单元处理。下面以 Linux x86-64 为例。

```sh
python3 tools/dci/dci.py adapter --language cpp tests/dci/ownership.hpp --compiler clang \
  --target x86_64-pc-linux-gnu --std c++20 --member-api tests/dci/ownership.toml \
  --placement-source tests/dci/placement.cpp --placement-source tests/dci/placement_helper.cpp \
  -o build/api.dcib
clang++ -std=c++20 -ivfsoverlay build/dci-api.placement.json -c tests/dci/placement.cpp -o build/placement.o
clang++ -std=c++20 -ivfsoverlay build/dci-api.placement.json -c tests/dci/placement_helper.cpp -o build/helper.o
clang++ -std=c++20 -c tests/dci/ownership.cpp -o build/ownership.o
```

Adapter 先展开宏，再用 Clang AST 定位构造表达式。覆盖文件只在构建生产端时使用，原库源码、方法签名和原生符号保持不变。每个构造表达式成功后，按实际地址和原生类型匹配当前调用的输出。同一个辅助函数可以多次用于不同输出，其他地址的临时对象不计入输出。跟踪支持指针别名、跨翻译单元的辅助函数、模板、嵌套宏以及显式调用的 `std::construct_at`。

构造函数自身抛异常时，C++ 清理已构造的子对象。调用抛异常或漏填输出时，Adapter 按成功构造顺序的逆序析构已记录的对象。例如辅助函数先构造 second，再构造 first，随后在返回前抛异常，Adapter 依次析构 first、second。所有输出就绪后才交付所有权指针。

自动跟踪要求同线程同步构造、唯一的入口方法定义和每个位置至多一次单对象构造。原库不能自行销毁已登记的输出。每个已列出的翻译单元都要使用同一份覆盖文件编译，漏用时链接会缺少对应的跟踪符号。未列出的单独编译代码无法自动观察。源文件、相关头文件或预处理配置改变时重新提取，生产端编译使用相同配置。生成的 `.placement.*.cpp` 含预处理后的源码和头文件，只保存在构建目录中。

已有二进制库可使用两种显式约定，均无需覆盖文件。

- `out_place = { first = "flag", second = "flag" }` 在 `expr` 中把初始为假的 `dci_live_first`、`dci_live_second` 传给原库的布尔状态参数。原库在对应对象构造完成后置真，退出时标志必须准确反映仍需调用方析构的对象。见 [Report](tests/dci/ownership.toml)。
- `out_place = { dst = "success" }` 仅用于原库保证正常返回必定构造完成、异常退出没有遗留活对象的接口。见 [PlaceOne](tests/dci/ownership.cpp)。

如果预编译库可能在部分构造后抛异常，又没有完成信号或回滚保证，仅凭裸指针无法恢复每个对象的生命周期。此时需要用跟踪覆盖文件重编生产端。

普通参数主要使用 `copy` 和满足条件的指针借用。非平凡对象需额外核对存储、构造来源、隐藏参数、间接传参以及由调用方还是被调方清理。移动后源对象可能只可销毁，不能默认已清零。创建、复制或接管的每份所有权都要对应一次有效释放。释放器必须与分配域配对，借用方不得擅自接管资源。

[原生值测试](tests/dci_native_values.py)中，`read_token(&t)` 为生产端按值参数执行一次复制，`take_token(t)` 转移所有权并执行一次移动。用计数器验证三次析构、零存活对象，也检查移后使用和伪造清理责任被拒绝。布局可传递和资源可正确释放要分别验证。

### 5.6 异常与非本地控制流

默认边界为 `no_unwind`，传播模式为 `forbidden`。外部异常、panic、`longjmp` 等不得擅自越界。生产端可以在边界内部捕获、终止或转换为显式结果。对默认策略下无法证明安全的外部、间接或递归调用，Vyx 导出检查可能拒绝生成契约。

共同展开要求生产端声明 `shared_abi`、传播标识一致、运行库兼容，并在相关编译和发布接口时使用匹配的 `--dci-unwind`。C++ Adapter 对应选项是 `--boundary shared_abi`。

| 已有的展开目标 | Vyxc 选项 |
| --- | --- |
| Windows x86-64 MSVC | `--dci-unwind dci.eh.msvc-cxx.v1` |
| Linux x86-64 | `--dci-unwind dci.eh.itanium-cxx.v1` |

`.vyi` 保留展开约定，消费方必须匹配。共享展开路径检查跨栈传播、局部析构顺序和函数局部静态初始化失败后的重试。对其他目标不得复用上述标识。详见[原生展开实现](runtime/mlir/unwind.vyx)和[异常测试](tests/dci_unwind.py)。

## 6. Core 的扩展契约

本节保留协议设计，方便编写 Adapter 和审查新后端。某种信息出现在 Schema 或生产端描述中，只表明存在表达方式。当前可用的 Vyx 操作以第 2 至 5 节和对应测试为准。

### 6.1 能力层级

层级按能力累积。`profile.level` 描述触及的最高类别。`conformance = "feature_subset"` 只承诺列出的能力，缺少符合性字段也不能视作 `full`。完整符合性要逐级满足要求，并说明目标、Profile、调用方向、直接与 Stub 范围和异常策略。

| 层级 | 能力类别 | 验收需要包含 |
| --- | --- | --- |
| L0 | 基础 ABI | C ABI、标量、指针、简单聚合、自由函数 |
| L1 | 高级 ABI | 修饰符号、具体实例、复杂聚合和目标调用帧 |
| L2 | 对象与资源 | 构造、析构、方法、基类偏移、所有权和 RAII |
| L3 | 虚表多态 | 虚调用、虚析构、槽、跳板、多继承、接收者调整和反向覆写 |

直接调用与 Stub 是逐操作选择的实现方式。某个对象可以用原生符号调用普通方法，同时需要 Stub 生成反向回调。单项能力通过验收仍不足以声明完整 L3。RTTI、异常传播、协程等能力独立声明。

### 6.2 位域、基类和运行时类型

- **位域**需要存储单元的字节偏移和大小、位偏移、位宽、符号性、位序、读写策略。读操作须按位序提取并在必要时符号扩展。写操作须保留相邻位。不得对位域生成普通可寻址借用。跨单元、volatile、atomic 等语义不完整时应调用声明的操作或拒绝。
- **基类调整**可使用 `constant` 的固定偏移、`table` 的表驱动位移或 `operation` 指向的已验证操作。虚基不能当作固定偏移。表方式必须给出表指针位置、入口位置、宽度、符号性和位移基准。多级调整逐步验证，不靠简单累加推测菱形继承中的地址。
- **派发**由 `exports.dispatch_tables` 表达。兼容字段 `vtables` 若与主字段并存，内容必须一致。每个调用要能确定接收者、地址点、槽、签名和必要的跳板或返回值调整。
- **运行时类型**通过 `runtime_type_operations` 显式表达。查询、实例判断、上下转型和名称查询分别声明。受检指针向下转型须给出源和目标类型、空值、失败表示、指针调整、借用与控制流条件。消费方不得解析生产语言私有 RTTI，也不能以强制转换代替受检操作。

构建 Stub 时要验证可用的生产端工具链、目标、对象模型、构造销毁、完整回调签名、线程附着、再入与状态所有权。缺少操作或后端能力时应停止生成。生产端插件接入见[扩展说明](tools/dci/EXTENDING.md)。

### 6.3 信任与范围

DCI 保证的是在契约真实、完整且实现匹配时按已验证的规则生成代码。它无法证明外部实现没有越界、悬垂指针、数据竞争或错误的分配释放配对。

Core 面向有稳定原生 ABI 的端点。JIT 只有在调用前已产生可验证的原生实体时才能按此方式接入。动态对象、移动 GC、解释器句柄、运行时锁、线程附着和动态异常传播需要单独定义。原设计中的 `DCI-Interp` 仍是独立方向，不计入当前的 Core 能力。

## 7. 排错与回归

| 现象 | 优先检查 |
| --- | --- |
| `expected {`、`expected :` | 检查记录体、字段类型和方法签名，补齐每个字段 |
| `DCI contract target mismatch` | 比较编译目标和 `decode` 所示的 `target`，用相同目标重新提取 |
| `DCI signature missing or unsupported in contract` | 对照 `exports.symbols` 的逻辑名、参数、结果、所有权、可见性和异常边界 |
| `DCI record layout mismatch` 或 `DCI aggregate ABI lowering mismatch` | 核对字段顺序、packing、对齐和本次构建的参数传递方案 |
| `DCI contract requires unsupported obligations or calling mode` | 检查 `consumer_modes` 与义务图，选择已实现的生产端路径，不能直接删除必要的义务 |
| 未定义链接符号 | 检查原始库、实例对象、生成模块的目标文件和生产端运行库是否一起参与链接 |
| 找不到相对路径下的契约 | 用 `--emit=deps` 查看实际依赖，核对发布的 `.vyi` 与契约的相对位置 |

可用 `--emit=mir`、`--emit=mlir`、`--emit=lowered-mlir` 和 `--emit=llvm` 比较语义调用、目标调用帧和最终符号。提交新绑定前，既要验证正常链接与运行，也要修改一项事实，确认错误契约无法通过。

| 验收入口 | 重点 |
| --- | --- |
| [dci_blocks.py](tests/dci_blocks.py) | 批量声明、完整签名、接口迁移、移走契约后的独立运行，以及 AArch64 聚合参数和返回值的不同传递宽度 |
| [dci_direct.py](tests/dci_direct.py) | 二进制解析、指针和直接调用、无 Python 消费 |
| [dci_records.py](tests/dci_records.py)、[dci_packed_records.py](tests/dci_packed_records.py) | 聚合、嵌套、packing 与独立生产端双向调用 |
| [dci_native_values.py](tests/dci_native_values.py)、[dci_unwind.py](tests/dci_unwind.py) | 非平凡值、清理责任、异常传播与重试 |
| [dci_member_ownership.py](tests/dci_member_ownership.py) | 成员消费、跨调用保留共享引用、多输出解包、异常与析构计数 |
| [dci_open_functions.py](tests/dci_open_functions.py) | 类型包、方法、`repr(C)` 实参、请求合并和布局反例 |
| [dci_classes.py](tests/dci_classes.py)、[dci_operators.py](tests/dci_operators.py) | 子类覆写、状态回收、运算符与下标 |
| [dci_rust_impl.py](tests/dci_rust_impl.py)、[dci_multilanguage.py](tests/dci_multilanguage.py) | 导入记录上的 `impl`、trait 回调、借用视图和资源 |
| [dci_rust_ownership.py](tests/dci_rust_ownership.py)、[dci_rust_outputs.py](tests/dci_rust_outputs.py) | 按值接收者、Box、Arc、Drop、跨线程和跨 crate 写入、panic 时逆序清理 |
| [project_cargo.py](tests/project_cargo.py) | 选择依赖、增量提取、缓存失效和静态链接 |
| [logger.py](tests/logger.py) | 下载或离线构建、自动提取、模板选择、增量构建和直接链接 |

在已配置的 CMake 构建目录运行下列命令，把 `build` 换成本地目录。可用 `ctest -N` 核对实际注册项。部分用例依赖 rustc、Zig 等外部工具链。日志用例需启用 `VYX_LOGGER_TESTS=1` 或设置 `VYX_SPDLOG_ARCHIVE`。

```sh
ctest --test-dir build --output-on-failure -R '^(language[.]dci_|build[.](cargo|logger)$)'
```
