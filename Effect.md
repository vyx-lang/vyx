# Effect 与事实语义所有权

[首页](README.md) · [项目与命令行](docs/projects.md) · [语言设计](设计文档.md) · [DCI 契约](DCI.md) · [编译器实现](compiler/effects) · [标准库反射](stdlib/std/reflect.vyx)

[属性入门](#2-从自定义属性到跨模块事实) · [迁移](#5-版本变体和迁移) · [反射](#6-反射的编译期与运行期) · [诊断与验收](#8-编译阶段诊断与验收)

第 1 至 8 节说明当前可用的语法、产物与回归入口。第 9 节保留面向后续设计的事实模型和实现约束。

Effect 描述**编译器知道什么，以及知道以后应当做什么**。例如 `@[reflect]` 让字段可被反射查询，`@[retain]` 把声明加入保留集合，`@[discard]` 在使用选中的旧接口时报告诊断。这里不推断函数是否执行 I/O、写内存或调度线程。

## 1. 五项能力怎样配合

| 能力 | 解决的问题 | 当前入口 |
| --- | --- | --- |
| Effect | 属性是否合法，归属哪个声明，会产生什么后果 | `@[...]`、`.attr`、`--emit=effects` |
| Migrate | 一个旧版本的函数或字段如何对应到当前声明 | `version`、`variant`、`migrate`、`fromSig` |
| Reflection | 哪些成员可查询，怎样取得有类型的借用或回调 | `reflect`、`getType`、`Type.of`、`std.reflect` |
| DCI | 外部布局、调用、控制流与释放责任有何依据 | `dcib_import`、`dci_open`、`dci_export`、`.dcib` |
| 语义可达性提前裁枝 | 哪些定义和实例需要生成，哪些必须保留 | 版本选择、实际引用、导出、`retain`、`reflect`、`discard` |

属性系统为这些能力提供输入。版本和变体先确定逻辑身份，迁移把历史拼写关联到当前声明，反射和调用检查使用该声明的可见性、类型和所有权。外部 ABI 事实另由 DCI 验证。可达性决定哪些实现需要继续生成。每一项都有自己的语义检查。

**使用者常用的三个入口**

- 只想记录包内元数据，定义 `.attr` 并选择 `consequence: record;`。
- 想通过旧名称读写当前字段，用 `@[migrate(...)]`。需要反射查询时再标记 `@[reflect]`。
- 想查看一个泛型到底实例化了哪些带属性的声明，在包含实际调用点的消费模块上运行 `--emit=effects`。

## 2. 从自定义属性到跨模块事实

### 2.1 定义属性

在一个空目录保存以下三个文件。`policy.attr` 中的 `demo.note` 继承 `demo.base` 的参数，限制为函数使用，要求提供 `mode`。

**`policy.attr`**

```text
attribute demo.base {
    version: 1;
    targets: [declaration];
    arguments { weight: u8 = 7; }
    consequence: record;
}

attribute demo.note {
    version: 2;
    targets: [function];
    extends: [demo.base];
    arguments { mode: enum("fast", "slow"); scale: f32 = 0.5; }
    consequence: record;
}
```

**`model.vyx`**

```vyx
module model;

@[record]
pub struct Box<T> { pub value: T }

@[demo.note(mode="fast")]
pub fn read<T>(box: Box<T>) -> T { return box.value; }
```

**`client.vyx`**

```vyx
module client;
use model;

fn main() -> i32 {
    return read(Box::<i32>{value: 40}) + read(Box::<i32>{value: 2});
}
```

### 2.2 对比源码与接口

以下命令使用 Linux 原生 SDK 和 POSIX shell，`vyxc` 指向已构建的编译器。

```sh
vyxc client.vyx --module-source model.vyx --attr policy.attr --emit=effects -o source.tsv
vyxc model.vyx --attr policy.attr --emit=vyi -o model.vyi
vyxc client.vyx --interface model.vyi --attr policy.attr --emit=effects -o imported.tsv
cmp source.tsv imported.tsv
vyxc client.vyx --interface model.vyi --attr policy.attr --emit=exe -o client
rc=0; ./client || rc=$?
test "$rc" = 42
```

`cmp` 无输出表示两份清单逐字节一致。该程序返回 42。这个例子能只链接消费模块，是因为使用的泛型体随 `.vyi` 发布，消费端可以实例化。独立编译的非泛型实现仍需链接相应对象或库。

本例调用了两次相同的 `read<i32>`，最终应当只有两个 `I` 行，分别对应 `Box<i32>` 和 `read<i32>`。把另一次调用换成新类型实例时，再观察清单的变化。

### 2.3 接入项目

沿用三个文件，增加 **`Vyx.toml`**，在清单目录执行 `vyxc build`。项目模式下每个源码文件都要声明模块，构建器按模块名扫描导入。`schemas` 属于 `[project]`。每个路径相对于声明它的包目录解析。

```toml
[project]
name = "effect_demo"
default = "app"
schemas = ["policy.attr"]

[targets.app]
kind = "exe"
sources = ["client.vyx", "model.vyx"]
```

独立编译多个定义文件时可重复传 `--attr`，例如 `vyxc client.vyx --module-source model.vyx --attr base.attr --attr note.attr --emit=effects`。CMake 的 `vyx_add_executable` 使用 `ATTRIBUTE_SCHEMAS`，构建链向依赖扫描、接口发布和对象编译提供同一组定义。不要依赖工作目录中恰好存在的 `.attr` 文件。

## 3. 属性语法与校验

### 3.1 用户可定义的范围

无参数可写 `@[record]`，有参数时写 `@[demo.note(mode="fast")]`。属性放在被修饰的声明前。名称可以分段，内建和编译器保留名不可重新定义。未知属性、同名 schema 重复定义、同一声明重复使用普通属性都会报错。可按多个历史来源叠加的 `migrate` 有专门规则。

| schema 成员 | 规则 |
| --- | --- |
| `version` | 必填，无后缀的正整数，标记属性定义版本 |
| `targets` | 必填，非空且无重复，列出允许标注的声明种类 |
| `extends` | 可选，按列表顺序继承父项的参数 |
| `arguments { ... }` | 必填，即使无参数也写 `arguments {}`。无默认值的参数必须传入 |
| `consequence` | 必填，只能选择 `record`、`retain` 或 `reflect` |

`targets` 的合法名字为 `module`、`use`、`type`、`field`、`variant`、`function`、`variable` 以及通用的 `declaration`。方法使用 `function`。这里的 `variant` 指枚举成员，与模块或函数的 `@[variant("fast")]` 选择器分属不同语境。

`extends` 继承参数，子项仍要明确给出自己的版本、目标和后果。可先写子项，所有文件加载完后再解析父项。父项之间及父子之间的参数不能重名，不能以重新声明覆盖。缺少父项、继承环和超出深度限制的继承链都会失败。

### 3.2 参数及其规范值

| 类型 | 合法用法 | 限制 |
| --- | --- | --- |
| `bool` | `enabled: bool = true;` | 使用布尔字面量 |
| 固定位宽整数 | `weight: u8 = 7;` | 按声明类型验范围，拒绝负无符号值、`isize` 与 `usize` |
| `f32`、`f64` | `scale: f32 = 0.5;` | 按目标浮点类型转换，清单中保留位模式 |
| `string` | `label: string = "api";` | 使用字符串字面量，输出统一转义 |
| `enum(...)` | `mode: enum("fast", "slow");` | 选项为标识符形式的非空字符串，实参必须属于该集合 |

自定义属性只接收与 schema 匹配的字面量。数字不写类型后缀。位置实参按继承后参数顺序绑定，允许后续命名实参，命名实参之后不能再写位置实参。未知、重复、多余或缺失的必填实参均会报错。

以下三种拼写得到相同的规范参数。

```text
@[demo.note(mode="fast")]
@[demo.note(7, "fast", 0.5)]
@[demo.note(scale=5e-1, mode="fast", weight=7)]
```

其清单字段为 `weight=7,mode="fast",scale=bits(1056964608)`。输出顺序由 schema 确定。默认值变更会改变有效定义，即使使用方没有显式填写这个参数。

### 3.3 三种后果

| 后果 | 内建简写 | 实际影响 |
| --- | --- | --- |
| `record` | `@[record]` | 记录规范事实。单独记录不会要求保留函数体 |
| `retain` | `@[retain]` | 标记需要保留的声明，防止只因没有普通调用就被裁去 |
| `reflect` | `@[reflect]` | 登记反射事实，并参与保留判断。实际可见成员还要经过权限检查 |

`version`、`migrate`、`discard`、`vis`、`platform`、DCI 和其他内建属性有各自的解析和处理逻辑。不能把这些名字任意填进 `consequence`。`.attr` 不能注册回调、改写语法、注入 MIR 或调用任意编译器函数。

## 4. 读取事实清单与发布接口

### 4.1 `VYX-EFFECT-FACTS` v2

`--emit=effects` 是单独的输出模式。省略 `-o` 时写到标准输出。每行以换行符结束，列以制表符分隔。下面用 `\t` 标记实际的制表符，保留空列。

```text
VYX-EFFECT-FACTS\t2
T\t目标三元组\titanium\t指针位宽\t展开ABI
F\t主体\t目标种类\t属性名\t属性版本\t后果\t规范参数\t提供模块
I\t声明主体\t属性名\t实例编码
```

| 行 | 怎样解释 |
| --- | --- |
| 头 | 首列为固定标识，第二列为格式版本 `2`。读取工具应先检查它 |
| `T` | 说明本次编译目标、Vyx 符号编码和指针位宽。没有选择共享展开 ABI 时最后一列为空 |
| `F` | 一行对应一条声明事实。主体包含模块、所属类型或实现、成员和必要的签名信息。最后一列记录提供者的逻辑模块身份 |
| `I` | 把带属性的泛型声明关联到实际闭合实例。记录使用 Itanium 类型编码，函数和方法使用具体符号 |

第 2 节示例在 Linux x86-64 上的部分结果如下。第一行末尾和第二行中间的空列都应保留。

```text
T\tx86_64-pc-linux-gnu\titanium\t64\t
F\tmodel::Box\ttype\trecord\t1\trecord\t\tmodel
I\tmodel::Box\trecord\tN5model3BoxIiEE
```

清单按稳定顺序输出。函数的主体标识中包含词法单元种类、长度和签名编码，版本化模块的逻辑身份也有内部编码。将主体当作不透明键，按完整主体与属性名关联 `F`、`I` 行。不要按短名合并不同重载、同名方法或不同数组长度。不要把输出顺序看成源码执行顺序。

`F` 的“属性版本”、模块的 `@[version("2.0.0")]`、项目包版本以及清单格式版本彼此独立。`--emit=effects` 反映声明和实例关系，不能当作最后会出现在可执行文件里的全部符号表。

### 4.2 跨模块交付

| 要取得的信息 | 生产端或查询命令 | 消费端 |
| --- | --- | --- |
| 模块、导入和 DCI 路径依赖 | `--emit=deps` | 构建系统安排扫描与依赖顺序 |
| 可复用声明、泛型体与 schema 签名 | `--emit=vyi -o model.vyi` | `--interface model.vyi`，也可用 `--interface-root` 指定接口目录 |
| 源码模块 | 原始 `.vyx` | `--module-source model.vyx` |
| 声明与泛型实例事实 | `--emit=effects` | 供审阅、差异比较与工具读取 |
| 原生 ABI 契约 | `--emit=dcib` 或独立 Adapter | `@[dcib_import("api.dcib")] extern "dci" { ... }` |
| 待生产端闭合的调用 | `--emit=dci-requests` | 交给独立工具 `close-functions` |

`.vyi` 发布用到的自定义 schema 及其父项签名。签名覆盖名称、版本、后果、目标、参数、类型、枚举选项、默认值和父项信息。消费方仍须加载匹配的定义。把 `demo.base` 的默认值从 `7` 改为 `8`，保留旧 `model.vyi` 重新编译 `client.vyx`，应得到 `attribute schema mismatch with producer interface`。应从同一套定义重新发布接口并编译依赖者。

清单是观测输出。跨模块编译使用源码或 `.vyi` 携带的声明和签名，不能把 `source.tsv` 作为 `--interface` 传入。平台限定与共享展开条件也会影响接口可用性。

## 5. 版本、变体和迁移

### 5.1 选择逻辑身份

- 模块头可写 `@[version("2.0.0")] module geometry;`。版本为三段十进制数字，每段除单个 `0` 外不能以零开头。
- 模块可再加 `@[variant("nightly")]`。有版本的模块也可给单独的自由函数或方法指定非空变体。模块已有变体时，内部函数不能再叠加变体。
- `adjust@2.0.0(40)` 选择无变体版本，`adjust@2.0.0["fast"](40)` 指定变体。可写 `use fast = geometry.adjust@2.0.0["fast"];`，之后调用 `fast(40)`。
- 同一逻辑模块可分多个文件声明，相同的模块事实合并，冲突会报错。模块名来自 `module` 声明。短名有多种解析结果时，用别名或更完整的限定名消歧。版本、变体会参与生成符号的区分。

### 5.2 一个同时使用旧字段、旧函数和变体的例子

**`geometry.vyx`**

```vyx
@[version("2.0.0")] module geometry;

pub struct Point {
    @[reflect]
    @[migrate("1.0.0", "2.0.0", "x", desc="改名为 left")]
    pub left: i32
}

@[variant("fast")]
@[migrate("1.0.0", "2.0.0", fromSig=fn compute(i32)->i32;, desc="改用 adjust")]
pub fn adjust(n: i32) -> i32 { return n + 2; }
```

**`legacy.vyx`**

```vyx
module legacy;
use geometry;
use update = geometry.compute@1.0.0["fast"];

fn main() -> i32 {
    var p = Point { x: 1 };
    p.x = 40;
    let r = getType(p).field("x").borrow(&p);
    return update(*r);
}
```

```sh
vyxc geometry.vyx --emit=effects
vyxc legacy.vyx --module-source geometry.vyx --emit=exe -o legacy
rc=0; ./legacy || rc=$?
test "$rc" = 42
```

这里无需再提供 1.0.0 的模块源码。`x` 和 `left` 共用一个字段，旧拼写的反射查询仍借用这个位置。`compute@1.0.0["fast"]` 命中当前的 `adjust` 变体。传入 40 后返回 42。运行中没有字符串路由或额外的版本注册表。

### 5.3 自由函数迁移

| 写法 | 哪个历史入口可用 |
| --- | --- |
| `@[migrate("1.0.0", "2.0.0")]` | 沿用同名同签名入口，泛型可按历史版本选择后再指定实参 |
| `@[migrate("1.0.0", "2.0.0", fromSig=fn compute(i32)->i32;)]` | 指定旧名与签名，按匹配的重载建立关系 |
| `@[migrate("1.0.0", "2.0.0", desc="请改用新名称")]` | 为迁移关系记录说明，不会仅因存在这段说明就在调用点告警 |

`fromSig` 的 `fn ...;` 末尾分号属于签名。当前可以重命名，参数数量、参数类型和结果类型仍须匹配，类型别名按解析后的类型校验。它不生成任意参数转换器。两个目标同时竞争同一个历史签名会报告歧义。需要变换参数时，提供一个具有旧签名的转接函数，并在函数体里显式转换。

`migrate` 的目标目前为自由函数或记录字段。源、目标版本须合法且不同，目标须等于所在模块版本。说明可省略，也可用字符串或 `desc="..."` 提供。若要在使用时提示迁移，请配合 `discard`。

### 5.4 字段别名与转换

字段的第三个参数是**历史名字**。可在同一字段叠加来自不同版本的多条关系，每条都写入 `F` 行。重复来源版本、多个字段争用同一历史名、目标版本不匹配都会报错。历史名保留当前字段的权限，不能借此越过可见性或借用限制。

只改名字时，构造、投影、借用与写入都使用当前字段的存储。需要改变值的表示时，在旧名后给出读取与写入两个单参数函数。以下 **`score.vyx`** 同时验证反射、转换和绑定方法。

```vyx
@[version("2.0.0")] module score;

pub struct Score {
    @[reflect]
    @[migrate("1.0.0", "2.0.0", "old", read_score, write_score)]
    pub doubled: i64
}

fn read_score(n: i64) -> i32 { return (n / 2i64) as i32; }
fn write_score(n: i32) -> i64 { return (n as i64) * 2i64; }

impl Score {
    @[reflect]
    pub fn add(&self, n: i32) -> i32 { return read_score(self.doubled) + n; }
}

fn main() -> i32 {
    var s = Score { old: 20 };
    let t = getType(s);
    t.field("old").write(&mut s, 40);
    if (s.doubled != 80i64 || t.field("old").read(&s) != 40) { return 1; }
    let add: fn(i32) -> i32 = t.method("add").bind(&s);
    return add(2);
}
```

```sh
vyxc score.vyx --emit=exe -o score
rc=0; ./score || rc=$?
test "$rc" = 42
```

| 操作 | 转换规则 |
| --- | --- |
| 以旧名称构造或覆盖 | `write_score` 将历史值转成当前字段值 |
| 以旧名称读取 | `read_score` 从当前值恢复历史表示。直接按值读取拥有型字段会移动它。通过共享借用做反射读取时不能移出所有者，读取函数应接受 `&New` |
| 借用字段 | 纯别名可直接借用。转换产生的历史值没有独立的可借用存储，需要先绑定结果或使用转换函数返回的合规视图 |

转换函数在声明模块内解析，须为可唯一确定的具体自由函数。用 `New` 和 `Old` 分别表示当前类型与历史类型，读取函数接受 `New` 或 `&New` 并返回 `Old`，写入函数接受 `Old` 并返回 `New`。返回的视图遵守读取函数的寿命约束。

## 6. 反射的编译期与运行期

编译器在声明处登记成员，并为具体类型生成元数据和有类型的访问操作。运行时可以按名字或索引查询。第 5 节示例中的 `t.method("add").bind(&s)` 生成持有接收者借用的函数值，调用时仍要遵守原借用的寿命。

| 接口 | 行为 |
| --- | --- |
| `Type.of(Score)`、`Type.of::<Score>()`、`getType(s)` | 得到可传递的 `TypeInfo<Score>`。查询具名值不移走所有权 |
| `abiName()` | 取得具体类型的 Itanium 编码 |
| `fieldCount()`、`methodCount()` | 只统计已登记且对当前模块可见的成员 |
| `findField(name)`、`findMethod(name)` | 查询索引，失败返回 `-1`。旧字段名与当前字段名指向同一索引 |
| `field("name").borrow(...)`、`read(...)`、`write(...)` | 在字段权限、借用和转换规则下进行有类型的访问 |
| `method("name").bind(...)`、`bind(index, ...)` | 绑定借用接收者。重载、动态名称或动态索引需要足够的函数类型上下文 |

动态绑定遇到缺失成员或签名不匹配会触发陷阱。先检查名称和函数类型，避免把未经检查的外部输入直接交给动态绑定。方法绑定当前支持借用接收者的固有方法，依赖接收者寿命的结果和需要跨环境写回的情形受到限制。

标准库的 `std.reflect` 模块随 **`std:std`** 包提供。项目中可写 `reflection = { sdk = "std:std", version = "0.1.0" }`，把 `"reflection"` 加入目标 `deps`，源码使用 `use std.reflect;`。`fields::<T>()`、`methods::<T>()` 返回公开成员表，支持 `count`、`at`、`find` 和迭代。`borrowField::<T,V>(&value, name)` 返回 `Option<&V>`，字段缺失、类型不符、地址未对齐或历史值需要转换时返回 `None`。标准库公开表不会泄露私有成员或仅对友元开放的成员。

## 7. 可见性、平台选择与提前裁枝

### 7.1 在使用处报告旧接口

把以下两个文件放在同一个目录。示例中 `demo.check` 和 `demo.compat` 共享首段 `demo`，所以可以直接访问 `current`。

**`compat.vyx`**

```vyx
module demo.compat;

@[vis(package | friend("partner.client"))]
fn current() -> i32 { return 42; }

@[discard(logLevel=warning, "请改用 current")]
pub fn previous() -> i32 { return current(); }

@[platform(windows)] {
    pub fn family() -> i32 { return 1; }
}
@[platform(linux, darwin)] {
    pub fn family() -> i32 { return 2; }
}
```

**`check.vyx`**

```vyx
module demo.check;
use demo.compat;

fn main() -> i32 {
    if (previous() != current()) { return 1; }
    return current();
}
```

```sh
vyxc check.vyx --module-source compat.vyx --emit=exe -o check
rc=0; ./check || rc=$?
test "$rc" = 42
```

`previous()` 的调用点会出现一次 `warning[W0501]` 并显示说明。删去包含 `previous()` 的 `if` 语句后，旧声明本身不会产生警告。

`@[discard]` 支持函数、方法和字段。调用、取得函数值、访问字段时按实际选中的声明报告。重载、泛型、trait 派发、别名和历史名称仍然遵循所选声明的策略。`logLevel` 与说明均可省略，说明也可写作 `desc="..."`。

| `logLevel` | 诊断 | 结果 |
| --- | --- | --- |
| `info` | `I0501` | 提示后继续 |
| `warning`，默认 | `W0501` | 警告后继续 |
| `error` | `E0501` | 使用时编译失败 |

禁止把 `warning` 缩写成 `warn`，也不能重复提供级别或说明。未使用的标记声明保持静默。是否生成它的实现还取决于构建模式和保留要求。

### 7.2 可见性表达式

`@[vis(...)]` 与 `@[visibility(...)]` 等价。默认私有，`private` 对应 `private` 范围，`pub` 对应 `world`。同一声明不能重复指定可见性。

| 范围 | 可访问方 |
| --- | --- |
| `private`、`module` | 当前逻辑模块，包括同模块的其他源文件 |
| `package` | 模块路径首段相同的使用方 |
| `friend("partner.client")` | 明确指定的逻辑模块 |
| `world` | 所有模块 |

`&` 取交集，`|` 取并集，交集优先，可用括号分组。声明所在模块始终可访问。授权根据逻辑模块名计算，文件移动不会因为目录位置改变授权。可见性也约束迁移后的入口和反射结果。

### 7.3 平台选择

`@[platform(...)]` 可标注模块分片、单条声明或一整块声明。列表内任一选择器匹配就启用，嵌套块还须满足外层条件。选择器可写标识符或字符串，匹配完整目标三元组或其中一个完整分量。带系统版本号的 `darwin23`、`android24` 等也可按基础系统名匹配。

不匹配的声明在语义处理前排除，其中的导入和类型不会成为当前目标依赖。源文件仍需能被词法扫描和正确分块。带平台条件的接口记录目标，不能把某个目标筛选过的接口当作无条件接口给另一个目标使用。

### 7.4 哪些实现会留下

| 情形 | 编译器行为 |
| --- | --- |
| 导入多个历史版本 | 先收集可解析的声明。导入的版本化源码中的函数和方法可延迟到实际需要时生成 |
| 只写了历史别名，从未调用 | 单有别名不要求生成旧函数体。实际调用、取函数值等引用才会产生相应需求 |
| 函数带 `retain`、`reflect` 或 DCI 导出要求 | 保留对应入口，继续处理它依赖的定义 |
| 普通完整可执行文件 | 保留 `main`、应发布的入口和必要依赖。符合条件的私有实现按实际引用移除 |
| 标有 `discard` 且未使用 | 完整可执行文件中没有额外保留要求时，即使旧接口是 `pub` 也可以被裁去 |
| 分开编译对象或发布接口 | 要为其他模块保留可调用的定义或可实例化的声明，不能只根据本模块调用点判断 |

例如一个旧函数依赖可选原生库。无使用、无保留要求时，整程序构建可以不引入那个链接依赖。若明确保留该函数，仍须提供其需要的库。反过来，调用方没有显式写出某个函数名，也可能通过函数地址、动态派发、析构或回调到达它。

语义阶段的按需生成和后端死代码消除处于不同阶段。前者能避免不必要的实例和旧版本实现进入后续流程，后者能清理已经生成但无引用的定义。不能靠裁枝跳过所有声明校验，也不能仅从 `--emit=effects` 判定链接产物中的符号。

## 8. 编译阶段、诊断与验收

### 8.1 从输入到产物

以下按依赖关系列出观察点。模块扫描、接口发布和实际编译可能分别运行这些步骤。

| 观察点 | 主要职责 | 实现 |
| --- | --- | --- |
| 属性定义 | 加载 `--attr`，解析父项，建立签名 | [schemas.vyx](compiler/effects/schemas.vyx) |
| 目标和模块身份 | 过滤平台、解析版本和变体、确定逻辑作用域 | [platform.vyx](compiler/effects/platform.vyx)、[versions.vyx](compiler/effects/versions.vyx) |
| 声明和参数 | 定位目标、规范化参数、建立 `EffectFact`、检查重复属性 | [annotations.vyx](compiler/effects/annotations.vyx)、[facts.vyx](compiler/effects/facts.vyx) |
| 名称和权限 | 检查可见性、迁移、调用点诊断与反射成员 | [visibility.vyx](compiler/effects/visibility.vyx)、[migrations.vyx](compiler/effects/migrations.vyx)、[discard.vyx](compiler/effects/discard.vyx)、[reflection.vyx](compiler/effects/reflection.vyx) |
| 使用点和实例 | 处理版本化函数体、泛型实例、保留要求和外部 ABI | [reachability.vyx](compiler/effects/reachability.vyx)、[实例队列](compiler/generics/jobs.vyx)、[DCI](compiler/dci) |
| 查询与生成 | 按输出模式发布接口、事实、MIR、MLIR 或原生制品 | [驱动](compiler/driver/driver.vyx)、[MIR](compiler/ir)、[代码生成](compiler/codegen/lower.vyx) |

需要检查声明结构时用 `--emit=ast`，查看语义阶段结果用 `--emit=mir`。查询事实时，驱动会准备语义和实例信息，然后输出清单。原生生成路径继续从 MIR 降到 MLIR。`derive`、`comptime`、`async` 有各自的语义和降低过程，不应假定每一个编译动作都有对应的 `F` 行。

DCI 属性只确定外部契约路径、声明和绑定关系。消费方对二进制契约另做签名、目标、传参、生命周期和展开检查。具体命令及 Stub 的责任边界见 [DCI.md](DCI.md)。

### 8.2 常见错误

| 诊断片段 | 检查和修复 |
| --- | --- |
| `unknown attribute schema` | 检查属性全名，给每个需要它的编译步骤提供 `--attr` 或项目 `schemas` |
| `attribute target mismatch` | 检查 `targets`，例如方法属于 `function`，字段属于 `field` |
| `invalid attribute enum value` | 传入枚举列表中声明的字符串 |
| `missing required attribute argument` | 补上没有默认值的参数，别遗漏继承参数 |
| `conflicting inherited attribute parameter` | 消除父项或子项的同名参数 |
| `attribute inheritance cycle` | 切断 `extends` 环，保留无环依赖 |
| `attribute schema mismatch with producer interface` | 统一父项和子项定义，重新生成相关 `.vyi` |
| `migration destination version mismatch` | 让目标版本与当前模块版本一致 |
| `fromSig does not match` | 核对历史参数数量、类型和结果，保留签名末尾的分号 |
| `ambiguous historical function migration` | 保证旧版本、变体和签名只映射到一个可见目标 |
| `converted historical field has no borrowable storage` | 先读取转换值，或直接借用当前存储字段 |

### 8.3 回归入口

在已配置的 CMake 构建目录里运行，按本机情况替换 `build`。

```sh
ctest --test-dir build --output-on-failure -R '^(language[.](effects|discard|version_reachability|platform|modules[.].*)|build[.]stdlib)$'
```

| 用例 | 验收内容 |
| --- | --- |
| [effect_schemas.py](tests/effect_schemas.py) | 参数规范化、继承、泛型实例、模块身份、接口签名与失配拒绝 |
| [version_reachability.py](tests/version_reachability.py) | 多版本共存、变体、旧名、重载选择、提前裁枝和必要依赖 |
| [discard.py](tests/discard.py) | 使用位置、三个诊断等级、未使用静默、跨模块调用 |
| [platform_selection.py](tests/platform_selection.py) | 模块分片、声明块、嵌套选择器和目标接口 |
| [check_visibility.cmake](tests/check_visibility.cmake) | 私有、包、友元与集合运算 |
| [check_reflection.cmake](tests/check_reflection.cmake)、[check_field_conversions.cmake](tests/check_field_conversions.cmake) | 反射绑定、权限、历史字段转换与借用 |
| [stdlib_reflect.vyx](tests/stdlib_reflect.vyx) | 标准库公开表、动态字段名、类型不匹配和方法调用 |

## 9. 后续设计约束

本节描述扩展 Effect 时应维持的语义。当前实现公开的是第 2 至 4 节的 schema、接口签名和 v2 清单。以下逻辑模型不对应可直接粘贴到 `.vyx` 或 `.attr` 的新语法。

### 9.1 实体、事实与有效范围

事实应当能回答五类问题。时间维度记录版本和迁移，空间维度记录目标、布局、模块与分配域，运行时维度记录调用、寿命和错误传播，编译期维度记录保留、实例化与生成阶段，事实维度记录来源、验证状态与依赖。

```text
Entity = (包, 模块, 版本, 变体, 声明种类, 声明身份, 闭合实参)
Fact   = (键, 实体, 规范值, 有效范围, 来源, 依赖, 验证状态, 指纹)
Effect = (处理器身份与版本, 适用阶段, 读取的事实, 允许产生的后果)
```

有效范围可以包括三元组、ABI、工具链、构建选项、模块版本、分配域和源制品身份。消费方必须在满足这些条件后才能复用事实。显示名相同不能代替身份相同。来源可信、验证通过、目标匹配也应分别判断。`F` 行只导出其中一部分信息。

### 9.2 处理、失效与固定点

后续如引入统一执行计划，应把派生事实、待验证义务、生成声明、保留决定、代码生成请求和失效请求分别记录。每项结果都应能追溯到输入、阶段和处理器版本。

1. **确定性**要求相同输入、目标、配置和处理器版本应产生相同的规范结果。不得隐式依赖时间、随机数、网络或未声明的全局状态。
2. **冲突检查**应指出同一实体在相同有效范围内产生的两条不兼容事实各自的来源。不得靠遍历顺序覆盖冲突。
3. **失效规则**应覆盖默认值、布局、ABI、调用责任和生成规则的变更，并记录依赖结果失效的原因。冻结后的事实集只能在下一轮显式更新。
4. **固定点计算**对每轮的事实快照执行已注册规则，规范化、排序并检查冲突，再比较变化。非单调循环、无限生成实体或无法收敛时必须失败，不能截断后宣布成功。

当前已经可验证的例子是父 schema 变化导致接口失配，以及相同闭合实例的稳定输出。通用的跨模块事实依赖图、任意阶段重跑和用户自定义编译器处理器仍属于设计范围。

### 9.3 信任边界

程序侧可以声明元数据。工具链侧负责目标、ABI 与产物。编译器内部处理器需要显式注册与分阶段授权。普通包不能借一个属性替换语法表、类型检查器、MIR 验证器或全局编译配置。执行构建脚本和解析属性是两条不同的路径。

标准库和泛型实例应按元素与成员的实际能力传播复制、移动、析构、分配和借用要求。跨语言路径还应保留异常和释放域的证据。面向 JIT 的扩展需先定义原生实体身份、有效期和失效规则，运行时动态状态不能冒充已经验证的编译期事实。
