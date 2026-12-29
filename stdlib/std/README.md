# std:std · 分配、位操作、语义版本与反射

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_reflect.vyx)

在项目的 `[dependencies]` 中加入 `base = "std:std"`，将 `base` 列入目标的 `deps`。按需导入下列模块。它们共用一个包，不依赖数学库或第三方原生库。

## 分配与释放

```vyx
module buffers;
use std.alloc;

fn run() -> Result<i32,AllocError> {
    let allocator = Allocator::system();
    var bytes = allocator.allocate_zeroed(Layout::new(64, 32)?)?;
    bytes.fill(42);
    bytes.resize(Layout::array::<u64>(32)?, true)?;
    let p = bytes.as_ptr();
    return Ok(p[0] as i32 + p[64] as i32);
}
fn main() -> i32 {
    return match run() { case Ok(n) => n, case Err(_) => 1 };
}
```

`Layout::of::<T>()` 取得单个值的大小与对齐。`array::<T>(n)` 检查乘法溢出，`new(bytes, alignment)` 要求对齐为非零的二次幂。两者都检查填充后的字节数能否用 `isize` 表示。

`allocate` 返回未初始化的原始存储，读取前应写入。`allocate_zeroed` 清零全部字节。零长度块不调用分配器，裸指针为空。`Allocation` 借用分配器，移动后由新的拥有者释放。释放的是字节存储，使用裸指针存入有析构责任的对象时，调用者需要先移出或析构对象。

`resize(layout, zero_tail)` 保留新旧长度中较短的前缀。传入 `true` 时清零新增字节。失败时原指针、布局和内容仍有效。成功后重新取得裸指针，使用期限截至下一次调整大小或释放。

`Allocator::new(acquire, release)` 接受一对拥有静态捕获的回调。分配回调接收字节数和对齐，失败时返回空地址。成功时须提供独立、足够大的存储。地址对齐错误会调用释放回调并返回 `Misaligned`。释放回调依次接收地址、原字节数和对齐。`system_allocate` 和 `system_release` 也可直接交给 `new::<T>`。

## 整数位操作

`use std.bits;` 导入支持 `i8` 至 `i128`、`u8` 至 `u128`、`isize` 和 `usize` 的函数。位序从最低位 0 开始，有符号整数按原位宽的补码处理。

| 操作 | 接口 |
| --- | --- |
| 统计 | `count_ones`、`count_zeros`、`leading_zeros`、`trailing_zeros`、`leading_ones`、`trailing_ones` |
| 宽度和幂 | `bit_width(0u64)` 为 0，`is_power_of_two` 仅对正二次幂返回真 |
| 重排 | `rotate_left(x, n)`、`rotate_right(x, n)` 按位宽对 n 取模，`swap_bytes(x)` 反转字节，`reverse_bits(x)` 反转各位 |
| 位段 | `extract_bits(x, offset, width)` 和 `replace_bits(x, offset, width, value)` 越界返回 `None`。写入只使用 value 的低 width 位 |

## 语义版本

```vyx
module versions;
use std.semver;

fn accepts() -> Result<bool,SemVerError> {
    let version = SemVer::parse("1.4.2+local")?;
    return version.satisfies(">=1.2.0, <2.0.0");
}
fn main() -> i32 {
    return match accepts() { case Ok(yes) => if (yes) { 0 } else { 1 }, case Err(_) => 2 };
}
```

`major()`、`minor()`、`patch()` 返回原文的十进制切片，可表示任意长度的版本号。`prerelease()` 和 `build()` 缺省时返回空切片。比较、相等判断和哈希都忽略构建元数据。检查完整拼写时用 `as_str()`，需要独立字符串时用 `to_string()`。

`satisfies` 接受完整版本、`*`、`=`、`>`、`>=`、`<`、`<=`、`^`、`~`。空格或逗号表示约束交集。预发布版本必须由至少一项相同主次补丁号的预发布约束明确选中。非法约束返回 `Err`。

## 反射

字段和方法用 `@[reflect]` 登记。可直接查看[编译期记录与运行时调用](../../Effect.md#6-反射的编译期与运行期)和[按成员 ID 绑定的示例](../../tests/stdlib_inventory.vyx)。

`use std.reflect;` 导入 `fields::<T>()`、`methods::<T>()` 和 `abiName::<T>()`。成员表可以通过 `find(name)` 查找已登记的公开成员，详见 [反射回归示例](../../tests/stdlib_reflect.vyx)。

普通 `Members<T>` 保持原 ABI 和按声明顺序的公开成员视图；短名字先比较长度，再在有效字节范围内比较。大型重复查找可显式使用 `indexedFields::<T>()` / `indexedMethods::<T>()`，返回 `IndexedMembers<T>`，同样提供 `count`、`at`、`iter`、`find`。当前少于 32 个（含历史别名）时仍使用小表线性扫描，较大的表由编译器只读构建开放寻址索引，不进行运行时分配。哈希只是候选定位：准确比较完整名字后才返回，包含别名、重载首选及可见性语义，哈希碰撞不会误命中。

```vyx
module reflection_example;
use std.reflect;

struct MyRecord { @[reflect] pub someField: i32 }
impl MyRecord {
    @[reflect] pub fn read(&self) -> i32 { return self.someField; }
}

fn main() -> i32 {
    let members = indexedFields::<MyRecord>();
    let methods = indexedMethods::<MyRecord>();
    let found = members.find("someField");
    if (match methods.find("read") { case Some(_) => false, case None => true, }) {
        return 1;
    }
    return match found { case Some(field) => field.id, case None => 2, };
}
```

`Type.of(T).findField` / `findMethod` 保留原首匹配顺序，并在命中后停止；常见短名字生成有长度守卫、未对齐安全的直接字节比较，而不是调用运行时排序比较。
