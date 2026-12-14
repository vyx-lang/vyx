# std:regex · UTF-8 正则表达式

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_regex.vyx)

在目标中添加 `std:regex` 依赖。项目会从[随包源码](vendor/pcre2/UPSTREAM.txt)构建 PCRE2。默认采用 UTF-8 和 Unicode 字符属性。

```vyx
module app;
use std.regex;

fn check() -> Result<bool, RegexError> {
    let pattern = Regex::compile("\\p{L}+-\\d+")?;
    return pattern.is_full_match("场景-42");
}

fn main() -> i32 {
    return match check() { case Ok(yes) => if (yes) { 0 } else { 1 }, case Err(_) => 2 };
}
```

[Regex](regex.vyx) 可以复用。`is_match` 搜索任意匹配，`is_full_match` 要求匹配覆盖整个输入。`find` 返回 `Result<Option<MatchSpan>, RegexError>`，没有匹配与执行错误可以分别处理。

`captures` 的结果借用模式。`get(0)` 取得整个匹配，`named("name")` 按组名查找。`start` 和 `end` 为左闭右开的字节偏移，适合对原 UTF-8 文本做范围切片。`compile_with` 支持更改大小写、多行、点号和字节模式。字节模式的结果可能不落在字符边界。
