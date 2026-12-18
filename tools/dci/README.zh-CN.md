# DCI 工具

[English](README.md) · [Vyx 首页](../../README.md) · [DCI 契约与实现边界](../../DCI.md) · [Effect](../../Effect.md) · [扩展指南](EXTENDING.md)

本目录包含生产端 Adapter、契约到 Vyx 的 Converter、契约校验与编码、Active Adapter 会话和 Stub 后端。
统一命令为 `python tools/dci/dci.py`。Vyxc 在编译期直接读取 DCIB 契约。

生产端负责源语言语义，消费端依据经过验证的事实执行目标平台上的操作。
契约承载闭合 ABI 事实；Active / Online Adapter 可以在构建期间请求新事实与实现产物。

## 统一 SDK 架构

SDK 1.1 使用同一套参数模型与注册接口组织内建和第三方实现，契约格式版本独立保持为 1.0。

```text
DCI CLI
    → 声明式参数表 → AdapterRequest
    → AdapterPlugin → 生产端事实
    → 校验 / 编码 / Stub / 产物交付
```

| 组成 | 作用 |
|---|---|
| `sdk_parameters.py` | 统一参数语义与标准拼写 |
| `OptionSpec` / `param()` | 声明参数类型、别名、支持语言与帮助文本 |
| `AdapterRequest` | `build_argv(request)`、`run(request)`、`doctor(request)` 共用的请求对象 |
| `AdapterPlugin` | 注册语言生产端及其参数和输入规则 |
| `CommandPlugin` | 注册 CLI 子命令 |
| `StubBackendPlugin` | 注册 Stub 编译策略 |

同一概念按 `dest` 合并为一个参数。例如 `--compiler` 是统一名，
`--cxx`、`--rustc`、`--zig` 是对应语言的兼容别名。
跨语言误用诊断由参数归属自动生成；新增语言通过注册声明接入，不需要另写核心 CLI 分支。

插件从内建注册、本地 `plugins/*.py` 和已安装包的 entry points 加载。
扩展点分别是 `vyx_dci.adapters`、`vyx_dci.commands`、`vyx_dci.backends`。

```sh
python tools/dci/dci.py plugins --json
```

该命令输出 SDK/契约版本、已注册实现，以及合并后的参数名称、形态和所属语言。
安装与完整扩展示例见 [EXTENDING.md](EXTENDING.md)。

## 环境与入口

需要 Python 3.10 或更新版本，以及所选语言的生产端工具链。
C++ 提取使用 Clang 作为结构化辅助工具，由选定的 Clang、GCC 或 MSVC 决定 ABI 事实；
Rust 使用选定的 rustc，Zig 使用 Zig。

下列命令在仓库根目录执行：

```sh
python tools/dci/dci.py --help
python tools/dci/dci.py doctor --language cpp --toolchain clang
python tools/dci/dci.py doctor --language rust
python tools/dci/dci.py plugins
```

Windows 也可使用 [dci.cmd](dci.cmd)。要在当前 Python 环境安装 `vyx-dci` 命令和校验依赖，请在仓库根目录运行以下命令。可编辑安装和插件 API 见 [SDK 扩展指南](EXTENDING.md)。

```sh
python -m pip install "./tools/dci[validate]"
vyx-dci --version
```

## 生成与检查契约

从仓库根目录运行，需要已安装的 [vyxc](../../README.md#安装-sdk) 和 Python 环境。若跳过上面的安装步骤，请用 `python -m pip install "jsonschema>=4.18"` 安装严格校验所用的库。Python 3.10 还需要 `tomli`。将以下源码保存为 `answer.vyx`，输出文件使用尚未占用的路径。

```vyx
module demo;
export "dci" {
    pub fn answer() -> i32 { return 42; }
}
```

```sh
vyxc answer.vyx --emit=dcib -o answer.dcib
python tools/dci/dci.py validate --strict answer.dcib
python tools/dci/dci.py inspect answer.dcib
python tools/dci/dci.py decode answer.dcib answer.json
python tools/dci/dci.py encode answer.json roundtrip.dcib
python tools/dci/dci.py convert answer.dcib --module native.demo -o binding.vyx
vyxc binding.vyx --emit=vyi -o demo.vyi
vyxc answer.vyx --emit=obj -o answer.o
```

`answer.dcib` 记录契约，`answer.o` 提供实现。Converter 生成的 `binding.vyx` 包含 `@[dcib_import(...)]` 和 `extern "dci"` 声明。Vyxc 编译该模块并核验签名。JSON 仅用于检查和显式转换。完整的链接和运行步骤见 [Vyx 双端示例](../../DCI.md#2-用-vyx-导出并调用两个函数)。

### 一套参数

`vyx-dci adapter` 一个概念只有一个参数。规范名与该语言的别名选中的是同一个东西，
统一名称用于共享概念；语言专用别名和选项只能在所属语言下使用：

| 规范名 | 各语言别名 | 含义 |
|---|---|---|
| `--compiler` | `--cxx`（cpp）· `--rustc`（rust）· `--zig`（zig） | 要运行的产出方编译器 |
| `--compiler-arg` | `--cxx-arg`/`--frontend-arg`（cpp）· `--rustc-arg`（rust）· `--zig-arg`（zig） | 给它的一个额外参数；可重复 |
| `--extractor` | `--clang`（cpp） | 结构化事实提取器（clang++/clang-cl） |
| `--extractor-arg` | `--clang-arg`（cpp） | 给提取器的一个额外参数；可重复 |
| `--namespace` | `--crate-name`（rust、zig） | 契约里记录的 DCI 命名空间 |
| `-o`/`--output`、`--triplet`/`--target`、`--debug-json`、`--stub-out`、`--artifact` | — | 所有语言都接受 |

各语言另外还声明只有自己懂的参数：C++ 有 `--toolchain`、`--std`、`-j`、
`--include`、`-I`、`--project-root`、`--scan-public-root`、`--cmake-build-path`、
`--compile-flags`、`--boundary`；Rust 有 `--edition`、`--deny-rejected`、
`--export-active-requests`、`--export-instance`；Zig 有 `--deny-rejected`。
用错别的语言的参数会直接报错并指出归属，不会被静默忽略：

```console
$ vyx-dci adapter --language rust tests/dci/ownership.rs --extractor clang++
dci: error: adapter option(s) belong to another language adapter: --extractor (--language cpp); this run is --language rust
```

`vyx-dci plugins --json` 会打印合并后的参数表（`parameters`），它就是插件声明的东西，
写法见 [EXTENDING.md](EXTENDING.md)。

### C++ 配置

#### 独立 Adapter 与 Converter

下列命令使用安装后的入口，示例路径需替换为实际的 C++ 头文件和输出目录。可直接复现的源文件、命令和运行结果见 [C++ 提取示例](../../DCI.md#31-提取普通函数)。

```sh
vyx-dci adapter --language cpp include/Api.hpp --toolchain clang -o contracts/Api.dcib
vyx-dci convert contracts/Api.dcib --module native.api --header Api.hpp -o src/native_api.vyx
```

未安装工具时，使用 `python tools/dci/dci.py` 的相同命令。
`converter` 和 `convertor` 是 `convert` 的别名。输出是普通 Vyx 模块，使用
`@[dcib_import(...)]` 和 `extern "dci"`，保留类型身份、公开基类、构造/析构函数、
方法、const 和 virtual 签名。Vyx 派生类依据这些签名实现 `override`；Consumer
将人工维护的声明与原始契约交叉验证。转换不测量或改变 ABI、ownership、lifecycle。
已有定义文件只有显式传入 `--force` 才能覆写。`--report` 保存不能表达的声明诊断；
`--deny-rejected` 使转换在这些诊断存在时失败。当前自动声明覆盖全局 C++ 类名和
可表达的方法/自由函数签名，未覆盖全部 C++ 语法。

ownership 的提取和规范化属于 Adapter。标量、引用和实测生命周期操作可以自动提供
部分事实；裸指针的保留、转移与释放需要生产端语义或库协议的权威声明。
事实缺失由 Adapter 拒绝，Converter 只消费契约，不推断所有权。
Qt 协议由 Adapter 的 SDK profile 提供。布局、继承偏移、虚表和 ABI 符号继续由
生产端编译器实测。导出范围由用户声明：`--export-type` / `--export-function`
选择精确实体；不带筛选的 Adapter 调用表示用户显式选择输入的公共头文件范围。
消费端调用、inline 定义不会选择或扩张范围。范围内可表达的实体全部输出，不能
表达的实体记录诊断；布局和基类依赖由 Adapter 测量以验证所选 API。

#### C++ 命名空间和函数模板

`--export-function "math::scale"` 精确选择命名空间内的自由函数。
`--export-function "math::*"` 扫描输入公共头中该命名空间直接声明的外部非内联标量函数。
带实参类型的选择器让 Clang 在未求值的调用表达式上完成查找、重载选择和模板推导。

```sh
vyx-dci adapter --language cpp math.hpp --toolchain clang --std c++17 \
    --export-function 'math::*' --export-function 'math::sum(int,int)' \
    --implementation math.cpp --instantiate-out build/instances.cpp -o build/math.dcib
vyx-dci convert build/math.dcib --module native.math -o build/math.vyx
```

`--implementation` 可重复指定生产端翻译单元。使用与实际构建一致的编译选项，Adapter 根据 Clang 输出的定义核对所选函数的链接名和异常边界。没有定义的调用会被拒绝。将生成的显式实例化源码同原库一起编译和链接。模板实例沿用其原生符号。

借用 `basic_string_view<char>` 的参数会在契约中标记视图布局。Converter 只在只读直接借用、平凡复制和析构、数据地址与字节数的布局均经确认时生成 `&str` 接口。对应的验收在 `tests/dci_records.py` 和 `tests/logger.py`。

#### C++ 运算符

`class-stub` 根据契约生成带运算符方法的 Vyx 模块和配套对象。

```sh
vyx-dci class-stub contracts/Api.dcib --header include/Api.hpp --class math::Number --compiler clang++ --module native.numbers --output-dir build/numbers
```

导入 `use native.numbers;` 后可用 `new_Number(...)` 构造，再直接写
`a + b`、`a += b` 或 `a == b`。算术、一元、位运算、赋值、比较、调用和
下标使用 Vyx 原有的运算符方法。具有固定 `noexcept` 签名的非成员运算符绑定到
左操作数的类型，包括通过 ADL 找到的友元。显式限定 Adapter 的导出时，在
`--export-function` 中列出希望公开的非成员运算符，例如 `math::operator-`。
用原生工具链链接生成的对象、Vyx 调用方和生产端实现。

按值返回的 C++ 对象交给 Vyx 包装记录析构。赋值运算修改原生左值，Vyx
的方法返回 `void`。若原生赋值返回引用，仍需在契约中声明其返回所有权。
借出标量引用的 `operator[]` 和 `operator*` 可用下面的契约标注把寿命绑定到
接收者。只有可变重载时，读、写都会调用该重载并要求独占借用。
C++23 静态下标和静态调用也使用 `a[i]` 和 `a(...)`。

```cpp
/* dci-ownership
{"math::Number::operator[](int) const":{"return":"borrow","borrow_from":"receiver"}}
dci-ownership-end */
```

普通 `convert` 会提示运算符使用 `class-stub`。C++ 特有写法通过显式方法调用。

| C++ 操作 | Vyx 方法 |
| --- | --- |
| 前置及后置 `++`、`--` | `pre_increment()`、`post_increment()`、`pre_decrement()`、`post_decrement()` |
| `&&`、`\|\|`、逗号 | `logical_and(other)`、`logical_or(other)`、`comma(other)` |
| `<=>` | `compare_three_way(other)`，并为缺少原生重载的关系运算生成方法 |
| 显式类型转换 | `to_bool()`、`to_i32()` 等 |
| `operator&`、`operator->`、`operator->*` | `address_of()`、`arrow()`、`member_pointer(other)` |
| C++23 多参数下标、`operator co_await` | `index_at(...)`、`index_at_mut(...)`、`await_operand()` |

按值的后置更新返回原值。前置更新返回原生类引用时，生成的方法执行更新并返回
`void`。标准 C++ 三路比较返回 `CppOrdering`，保留 `Unordered`。
`logical_and` 和 `logical_or` 调用 C++ 重载，调用前会求值两个操作数。
Vyx 的 `&&` 和 `\|\|` 仍按短路规则求值。裸指针沿用 Vyx 的调用者寿命规则，
成员指针形参需要生产端提供可以验证的载体。

标量/null 默认参数是原始签名上的声明事实。Converter 生成可支持的 Vyx 默认参数，
Consumer 在调用处补齐参数，仍直接调用原生符号。内置常量表达式和枚举常量交由
生产端编译器求值。未知或动态默认值记录诊断，要求调用者显式提供参数，不生成
省略参数的包装重载。`cpp_include` 引用原始 API 头文件。
提取器与生产端编译器或配置不一致时，也不采用其展开的默认值；原生完整签名仍可
通过显式参数调用。

#### 项目构建与已有绑定

C++ 库可由 `[hooks]` 中的 Vyx 脚本准备。构建脚本选定头文件、目标和编译选项，调用 Adapter，并将 `.dcib`、位码或原生库放到目标能查找的位置。已经维护完整声明时可以跳过 Converter，直接编译这些声明。

- [std:logger](../../stdlib/logger/README.md) 使用[构建脚本](../../stdlib/logger/build/prepare.vyx)和[固定声明](../../stdlib/logger/native/bindings.vyx)。脚本只准备目标所需的契约和实例。
- [std:cacao](../../stdlib/cacao/README.md) 用[成员选择表](../../stdlib/cacao/build/device.toml)指定原始类型、方法和所有权，通过 [`dci_feature`](../../stdlib/cacao/native/bindings.vyx) 保留后端差异。
- `python tools/dci/dci.py cpp-import --help` 说明[独立的 C++ 准备工具](cpp_auto_import.py)所需的配置。该工具的 `[target.app]` 和 `dci_imports` 由它自己读取。当前 `vyxc build` 使用 [`[targets.app]` 和构建钩子](../../docs/projects.md#包构建脚本与缓存)，不会自动执行 `cpp-import`。

| Adapter 选项 | 作用 |
| --- | --- |
| `--toolchain`、`--compiler` | 选择生产端工具链以及实际执行的编译器 |
| `--extractor` | 指定结构化提取工具 |
| `--triplet` 或 `--target` | 选择与制品相同的目标 |
| `-I`、`--std`、`--compiler-arg`、`--extractor-arg` | 指定包含目录、语言标准和对应工具的参数 |
| `--cmake-build-path`、`--compile-flags` | 读取编译数据库或额外编译选项 |
| `--boundary` | 选择异常边界。共享展开需同时满足下文的目标、调用方和清理约束 |

### Rust 配置

下面的[所有者示例](../../tests/dci/ownership.rs)适用于 x86-64 Linux 和 Windows MSVC，需要 Rust、标准库及能读取对应 rustc 位码的 Clang。生成的静态库也可以命名为 `owners.lib`。

```sh
python tools/dci/dci.py adapter --language rust tests/dci/ownership.rs --namespace owners --compiler rustc --native-lib-out owners.a --deny-rejected -o owners.dcib
python tools/dci/dci.py validate --strict owners.dcib
python tools/dci/dci.py convert owners.dcib --module test.owners -o owners.vyx
```

普通 Rust 函数和公开记录的调用约定由 rustc 测量。非平凡所有者、`Drop`、`Box<T>`、`Arc<T>` 和 `MaybeUninit<T>` 的支持范围见 [Rust 所有者](../../DCI.md#rust-所有者)。切换目标、工具链或影响 ABI 的编译选项时，同步生成契约和原生实现。

[在 Vyx 项目中导入 Cargo 库](../../DCI.md#vyx-项目导入-cargo-库)时，`vyxc build` 按目标选择包，自动提取契约、生成模块和链接静态库。`--manifest-path` 选择 Cargo 清单，`--package` 选择工作区包，`--item` 限定公开路径，`--features`、`--no-default-features`、`--locked`、`--offline` 交给 Cargo 处理。`--cargo-build-info` 记录输入、环境和链接要求，`cargo-target/` 目录由该配置独占。

`&mut MaybeUninit<T>` 输出由 Adapter 沿 Cargo 依赖图定位写入者，`source.cargo.output_writers` 记录实际跟踪的包。独立 rustc 构建可使用 `--helper-rlib`。详见[跨 crate 输出](../../tests/dci_rust_outputs.py)和[增量构建测试](../../tests/project_cargo.py)。

`convert` 将字段公开且可平凡析构的可表示 Rust struct 生成 Vyx 的 DCI 记录。
默认 Rust 布局按 rustc 实测的字段偏移声明，`#[repr(C)]` 布局沿用其字段顺序。
导入记录后可在另一个 Vyx 模块写 `impl Reading { ... }`，或写
`impl Rank for Reading { ... }` 实现 Vyx trait。扩展可通过 `.vyi` 分离编译，
实例布局及析构仍由导入契约定义。

未闭合泛型定义不能作为具体 ABI 实体导出。带数据的枚举、缺少生命周期证据的 `Drop` 类型，
以及 Adapter 无法验证的签名仍可能被拒绝。开放泛型请求走下面的构建期路径。

## 原生类和成员

Clang Adapter 的 `--member-api` 从原始头文件选取成员，支持 x86-64 Windows MSVC、x86-64 Linux 和 Android ARM64。在 `demo.hpp` 中，假定 `demo::Source::Create(int)` 返回 `std::shared_ptr<Source>`，虚方法 `Read(int) const` 按值返回 `std::vector<int>`。

```toml
[shared]
Source = "demo::Source"
[values]
Numbers = "std::vector<int>"
[members]
"Source::Create(n:i32) -> Source" = ""
"Source.Read(add:i32) -> Numbers" = ""
"Numbers.at(index:u64) -> i32" = ""
```

```sh
python tools/dci/dci.py adapter --language cpp demo.hpp --compiler clang++ --std c++20 --target x86_64-unknown-linux-gnu --member-api demo.toml -o demo.dcib
python tools/dci/dci.py validate --strict demo.dcib
python tools/dci/dci.py convert demo.dcib --module demo.native -o native.vyx
```

`::` 指定静态成员，`.` 借用所有者，`!` 独占借用所有者。类形参默认按共享借用传递，可显式写作 `dst:&mut Numbers`。空字符串表示直接调用同名成员。非空值是单个 C++ 表达式，可用于字段、描述符和原生常量，按可信生产端源码审阅。共享对象的显式克隆和所有类的析构由 Adapter 提供。

[契约定义](schema/dci-1.0.schema.json) 中，自由函数和成员共用 `parameterOwnership` 和 `returnOwnership`。类返回值由调用方析构，Adapter 输出 `owned`。旧写法 `own` 仅兼容类返回值。标量及 `void` 结果使用 `copy`。

`native-members-v1` 还支持以下参数，见[完整清单](../../tests/dci/ownership.toml)与 [Vyx 调用](../../tests/dci/ownership.vyx)。

- `item:move Ticket` 在 Vyx 侧按值传入，移交原生对象。调用抛异常也会清理被消费的对象。
- `peer:share Host` 在 Vyx 侧接收 `&Host`。仅限 `[shared]`，生产端复制一份强引用，原所有者仍可用。
- `dst:out Ticket` 在 Vyx 侧省略。生产端将标量零初始化，对可默认构造的类准备一个已构造的左值。如果原 API 接收指针，可以使用表达式 `test::Host::Write(&dst,n)`。

默认同名调用将 `move` 和 `share` 参数用 `std::move` 传给 C++。手写表达式中可直接访问这些局部变量，需要右值时显式写 `std::move(item)`。非 `void` 返回值在前，输出按清单顺序追加。零个、一个和多个结果分别得到 `Result<(),i32>`、`Result<T,i32>` 和 `Result<(T,U,...),i32>`。所有输出就绪后再交付。异常返回 `Err(-3)`，共享指针输出或返回值为空时返回 `Err(-4)`。

无默认构造函数的 `out T` 默认接收指向最终存储的空 `std::optional<T>&`。C++ 端调用 `emplace` 原地构造对象。成功时 Adapter 只移交所有权指针，即使 `T` 同时删除了复制和移动构造函数也能使用。每个输出独立记录构造状态，允许乱序填充。正常返回时缺少任意输出会得到 `Err(-5)`。失败时回收所有已完成构造的结果，包括普通返回值。

如果原生接口需要 `T&` 或 `T*`，可在清单中用 `out_init` 指定具名类输出的初值。不可移动类型可用同类型纯右值，例如 `"Host::Init(item:out Pinned, n:i32)" = { out_init = { item = "test::Pinned(n)" } }`。也可用同一表中的 `expr` 指定调用表达式。构造表达式按输出声明顺序执行，可引用输入参数。已有绑定需重新提取契约和配套位码并重新编译消费端。见 [Pin、Init、Pack 与 Seed](../../tests/dci/ownership.toml)。

原生方法通过 `T*` 或 `void*` 执行 placement new 时，用 `out_place = ["first", "second"]` 选择未初始化的类输出。对入口及构造辅助函数所在的每个翻译单元指定一次 `--placement-source`。Adapter 使用 Clang 和同版本 libclang 定位预处理后的构造表达式。生成 `api.dcib` 后，用同一份 `-ivfsoverlay dci-api.placement.json` 分别编译这些原始文件。生成的覆盖文件含展开后的源码和头文件，仅保存在构建目录。

自动跟踪支持指针别名、跨文件辅助函数、模板、嵌套宏和显式调用的 `std::construct_at`。同线程的构造完成后，按地址和类型匹配当前调用的输出。失败时按成功构造的逆序析构。每个输出位置至多构造一次，析构由所有者负责。未列出的独立对象无法自动跟踪。已有二进制可通过 `flag` 传递原库的完成标志，或在异常时保证无活对象的前提下使用 `success`。完整用法和限制见 [原生指针与 placement new](../../DCI.md#原生指针与-placement-new)。

保持 `dci-demo.bc` 与 `demo.dcib` 相邻。Vyxc 按契约校验声明和位码，展开成员表达式，并链接原始库和 C++ 运行库。程序无需携带这两个文件。见 [独立对象测试](../../tests/dci_members.py) 和 [Cacao 清单](../../stdlib/cacao/build/device.toml)。

也可以把 Converter 产生的绑定纳入版本管理。不同 SDK 的可选声明用 `@[dci_feature("read")] { ... }` 标在 `extern "dci"` 内的类型组或类内的方法组上。在提取当前 SDK 时传入 `--member-feature read=on` 或 `--member-feature read=off`，生产端清单仍须与 SDK 相符。Vyxc 对启用组逐项检查签名，未定义的特性名会报错。见 [Cacao 固化绑定](../../stdlib/cacao/native/bindings.vyx)。

## C++ 共享对象与按值结果

当接口返回 `std::shared_ptr<T>`，或虚方法按值交回 STL 容器时，可以在生产端用 `project-cpp` 选择操作。清单中的表达式会参与原生编译，请按 C++ 源码审阅。以下示例假定 `demo.hpp` 提供 `demo::open()` 和 `demo::Base::items()`。

```toml
[values]
Numbers = "std::vector<int>"

[calls.create]
call = "demo::open()"
result = "Base"

[calls.items]
args = ["object:Base"]
call = "object->items()"
result = "Numbers"
```

```sh
python tools/dci/dci.py project-cpp --header demo.hpp --namespace demo --prefix demo_instances --output-dir out demo.toml
clang++ -std=c++20 -I. -c out/instances.cpp -o out/instances.o
python tools/dci/dci.py adapter --language cpp out/api.hpp --toolchain clang --compiler clang++ --extractor clang++ --target "$(clang++ -dumpmachine)" --std c++20 --artifact out/instances.o -o out/demo.dcib
python tools/dci/dci.py validate --strict out/demo.dcib
python tools/dci/dci.py convert out/demo.dcib --module binding --deny-rejected -o out/binding.vyx
```

可以传入多个 TOML 文件，名称必须唯一。`Base` 表示 `std::shared_ptr<demo::Base>`，`Base?` 参数允许传空指针。`[values]` 指定保存原生值的具体类型。`init = { info = "Options" }` 在调用前构造 `demo::Options info{}`，`fields = { "info.count" = "n" }` 对成员赋值。

生产端以 C++ 链接名导出操作。返回值是状态码，零表示成功，非空结果写入最后一个输出指针。缺少输出位置、必需对象为空、标准异常、空共享结果和其他异常分别返回 `-1`、`-2`、`-3`、`-4` 和 `-100`。用 `last_dci_error()` 读取当前线程最近一次错误，下一次错误会覆盖内容。共享对象和按值结果由原生端分配，使用方对每个成功取得的句柄调用一次相应的 `release_类型名`。原始指针不携带动态类型，库应封装句柄并管理借用和释放。链接时加入实例对象和上游库。参见 [独立测试](../../tests/dci_projection.py)。

可重复使用 `--header` 指定需要顺序包含的 C++ 头文件。`init` 可引用 `[values]` 中定义的类型别名。可选的 `before` 数组在字段赋值之后、`call` 之前依次执行各个表达式，适用于原生输出参数和错误检查。示例见[独立生产端与消费端测试](../../tests/dci_projection.py)。

## 开放泛型与 Active Adapter

Active / Online Adapter 是 Adapter 的一种事实生产模式。
“Online”表示构建期间可调用，不要求联网。

```text
Vyx 调用点 → 闭合请求 → 生产端约束检查与实例化
           → 已验证事实 + 实现产物 → 原生链接
```

重载选择、trait/concept 检查、模板实例化和单态化由生产端执行；
Vyx 不重新实现这些源语言规则。表示兼容的类型可以参与受支持的操作，
该路径不做通用对象布局转换。

### 函数请求与记录布局

1. 在 `extern "dci"` 中声明完整的泛型记录、字段和方法签名。调用点的类型参与 Vyx 类型检查。
2. `vyxc ... --emit=dci-requests -o calls.tsv` 输出已使用的闭合实例、目标符号及记录布局。`@[repr(C)]` 记录可按[布局约束](../../DCI.md#33-谁完成实例化)作为类型实参。
3. `python tools/dci/dci.py close-functions --help` 可查询生产端参数。实际构建时由 C++ 编译器或 rustc 实例化，核对布局并产出对象或静态库。
4. 编译应用时将实现和生产端运行库加入链接。最终程序直接调用已生成的入口。

完整命令见 [Pair 方法示例](../../DCI.md#32-在-vyx-中声明记录和方法)。[开放泛型测试](../../tests/dci_open_functions.py)覆盖类型包、布局不匹配和两种生产端。`dci_close_instances.py` 是另一个独立辅助程序，当前驱动使用显式的 `dci-requests` 输出。

### 协议与产物 API

| 模块 | 职责 |
|---|---|
| `active_protocol.py` | 查询、解析结果、环境身份、实体/请求/产物包键 |
| `active_cpp.py`、`active_rust.py` | 生产端会话与语义检查 |
| `artifact_bundle.py` | 内容验证、确定性清单与原子发布 |
| `stub_backend.py` | external 后端的 `emit` / `compile` 命令协议 |

Active Adapter 模块是 Python API，不是额外的 CLI 子命令。
产物包关联事实、实现文件和依赖；物化失败时不得发布不完整结果。

## 生命周期、异常与 Stub

`native-members-v1` 的传参规则见[原生类和成员](#原生类和成员)。[类覆写测试](../../tests/dci_classes.py)用 `class-stub` 创建实际 C++ 子类，[多语言测试](../../tests/dci_multilanguage.py)用 `rust-trait-stub` 让 Rust trait 方法回调 Vyx。创建和编译 Stub 属于生产端构建步骤。使用者仍需链接其实现。

默认禁止异常穿过边界。共享 C++ 展开要求契约和 `--dci-unwind` 都选择兼容的 ABI，当前覆盖 x86-64 Windows MSVC 与 Linux。详见[异常与非本地控制流](../../DCI.md#56-异常与非本地控制流)。独立验证器能检查跨模块义务图，当前直接消费仍拒绝非空义务图及要求强制图验证的契约。

## 工具与验证

[Schema](schema/dci-1.0.schema.json) 定义契约结构，[dcib.py](dcib.py) 处理二进制编解码，[dci_validate.py](dci_validate.py) 负责独立校验。[Vyxc](../../compiler/dci) 在编译期检查本次使用的事实，包括目标、签名、布局和资源责任。工具通过校验后仍应编译实际使用方，运行独立链接的程序。

在[配置好的构建目录](../../docs/build.md)核对已注册用例，再执行测试。

```sh
ctest --test-dir build -N -R '^(language[.]dci_|build[.](cargo|logger|cacao)$)'
ctest --test-dir build --output-on-failure -R '^(language[.]dci_|build[.]cargo$)'
```

[诊断与回归清单](../../DCI.md#7-排错与回归)列出每组测试的前提与覆盖范围。图形设备与日志源码等可选条件见 [Cacao](../../stdlib/cacao/README.md) 和 [logger](../../stdlib/logger/README.md)。
