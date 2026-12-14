# std:format · 终端颜色与文本对齐

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_format.vyx)

构造插值文本用 [String](../README.md#字符串与切片)，下面的示例给已有文本添加样式和对齐。

项目中声明 `format = "std:format"`，给目标添加 `deps = ["format"]`，再导入 `std.format`。只需系统 API 和 Vyx 运行库。

```vyx
module example;
use std.format;

fn main() -> i32 {
    let out = Console::stdout();
    let label = align("成功", 8, Align::Center, '-');
    let ok = Style::new().fg(Color::Green).bold();
    if (!out.writeln(label.as_str(), ok)) { return 1; }
    return 0;
}
```

在支持颜色的终端中，示例用绿色粗体输出 `--成功--`。重定向到文件时默认只保留文字和换行。

## 选择输出流

`Console::stdout()` 与 `Console::stderr()` 分别检测对应输出流。`is_terminal()` 只查询该流是否连接终端。`write(text)` 与 `writeln(text)` 都可以把样式作为第二个参数，两者均刷新输出并以 `bool` 报告是否成功。后者还会在样式结束后换行。

可在创建时指定模式，例如 `Console::stderr(ColorMode::Never)`。

| 模式 | 输出行为 |
| --- | --- |
| `ColorMode::Auto`（默认） | 终端启用样式，管道或文件关闭样式。非空的 `NO_COLOR` 或 `TERM=dumb` 也会关闭样式。 |
| `ColorMode::Always` | 始终生成 ANSI 样式，适用于后续仍会解释控制序列的管道。 |
| `ColorMode::Never` | 关闭样式。与自动关闭时一样，文本内已有的 SGR 样式也会被去掉。 |

Linux、macOS、FreeBSD 和 Android 通过 `isatty` 判断终端。Windows 控制台按 UTF-16 写入，按需启用 VT 处理并在写入后恢复之前的模式。自动模式在启用失败时退回纯文本。重定向时写 UTF-8，换行按系统标准流规则处理。

## 组合和嵌套

`Style::new()` 创建无样式的值。`fg(color)`、`bg(color)` 分别设置前景与背景，重复设置以最后一次为准。每次调用返回新值，原样式可继续复用。

- `Color::Black`、`Red`、`Green`、`Yellow`、`Blue`、`Magenta`、`Cyan`、`White` 及对应的亮色，如 `Color::BrightBlue`。
- `Color::Indexed(208)` 使用 256 色调色板。`Color::Rgb(20, 140, 255)` 使用 RGB 真彩色。各分量都为 `u8`。
- `Color::Inherit` 保留当前终端颜色，`Color::Default` 显式切回终端默认色。
- 可叠加 `bold()`、`dim()`、`italic()`、`underline()`、`blink()`、`reverse()`、`hidden()`、`strike()`。实际显示效果取决于终端支持。

`style.is_plain()` 判断是否没设置样式。`style.paint(text)` 直接构造含 ANSI 序列的 `String`，不查询环境。非空文本有样式时会在末尾重置，遇到嵌套片段的 `ESC[0m` 或 `ESC[m` 时恢复后续文字的外层样式。也可以单独取 `style.prefix()` 和 `reset()`。

`strip_style(text)` 仅去掉 SGR 样式，保留其他控制序列和不完整的转义。请勿依靠它过滤不受信任的终端输入。

## 单行宽度

`display_width(text)` 忽略 SGR，按常见终端列宽估算单行文本。常用中日韩字符和多数 emoji 占两列，常见组合重音、肤色修饰符和变体选择符不单独占列。支持简单的 emoji 零宽连接序列。复杂字素的显示可能与终端不同。换行和制表符按零列处理，调用方应先分行、展开制表符。

`align(text, columns, side, fill)` 默认左对齐、空格填充。可选择 `Align::Left`、`Align::Right` 或 `Align::Center`，居中时多出的一列放在右边。宽度足够时保留原文，不截断。填充字符宽度为零或剩余空间不足以容纳一个宽字符时改用空格。
