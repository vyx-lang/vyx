# std:args

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_cli.vyx)

[vyxc 的选项表](../../compiler/driver/cli/schema.vyx) 也使用这个包。Bash 补全兼容 macOS 自带的 Bash 3.2，见[补全测试](../../tests/stdlib_cli.py)。

`Args` 保存进程启动时的 UTF-8 参数。用 `CliSchema<K>` 定义选项，`Args::parse(&cli)` 返回 `Result<CliMatches<K>, String>`。调用方决定如何显示错误、打印帮助和设置退出码。

## 一个可运行的程序

在项目的 `Vyx.toml` 中声明依赖。

```toml
[project]
name = "paint"
default = "paint"

[dependencies]
args = "std:args"

[targets.paint]
sources = ["main.vyx"]
deps = ["args"]
```

将下面的代码保存为 `main.vyx`。

```vyx
module paint;
use std.args;

derive(Copy, Eq)
enum Key { File, Help, Quiet, Offset, Mode, Output }

fn main() -> i32 {
    var cli = CliSchema<Key>::new("paint", Key::File, "Draw an image.", "FILE", 1, 1, "a.png");
    cli.flag(Key::Help, "--help", "-h", "Show help.");
    cli.standalone(Key::Help);
    cli.flag(Key::Quiet, "--quiet", "-q", "Suppress output.");
    cli.integer(Key::Offset, "--offset", "-n", "N", "Signed offset.", "-2");
    cli.words(Key::Mode, "--mode", "MODE", "Choose a mode.", "rgb gray", "", "-m");
    cli.text(Key::Output, "--output", "PATH", "Write to this file.", "b.png", CliRepeat::Once, "-o", true);
    return match Args::parse(&cli) {
        case Err(e) => report(e.as_str(), 2),
        case Ok(args) => if (args.has(Key::Help)) {
            report(cli.schema().help(args.command).as_str(), 0)
        } elif (args.has(Key::Quiet)) { 0 }
        else { report(cli.parsed_json(&args).as_str(), 0) }
    };
}

fn report(text: &str, status: i32) -> i32 {
    print(text);
    return status;
}
```

运行 `vyxc run -- -n-2 --mode=gray -o b.png a.png`，程序会输出以下结果。

```json
{"command":"","operands":["a.png"],"options":{"offset":-2,"mode":"gray","output":"b.png"},"tail":[]}
```

用 `vyxc run -- --help` 查看帮助。`standalone` 让帮助选项可以单独使用，跳过必填项、位置参数数量和冲突检查。未知选项、缺失值和类型错误仍会在扫描时报告。

## 定义命令和选项

- 键可用 `derive(Copy, Eq)` 的枚举或整数。构造函数的第二个参数保留给位置参数。多个拼写可以绑定同一个键，查询时按键归并。
- `new(program, operand, summary, syntax, minimum, maximum, sample, modes, tail)` 创建根命令。后三组参数可按需省略。根命令默认接受任意个位置参数，`maximum = -1` 表示没有上限。
- `command(name, summary, syntax, minimum, maximum, sample, modes, tail)` 追加一个子命令，后续声明归它所有。子命令默认不接受位置参数。第一项实参匹配已注册的子命令时进入该命令，否则按根命令解析。根命令的选项不会自动继承。
- `modes` 是用空格分隔的第一位置参数候选值，计入位置参数数量。`sample` 是生成示例所需的位置参数，也用空格分隔。包含空格的真实参数应作为一个字符串传入。
- `flag` 注册无值开关，`text` 注册文本，`integer` 校验有符号十进制 `i32` 和指定上下界，`words` 校验用空格分隔的候选词。长名带 `--`，短名是 `-` 加一个 ASCII 字母，无短名传空串。
- `CliRepeat::Once` 拒绝重复，`Last` 取最后一次，`Append` 在 JSON 中按出现顺序输出数组，保留整数、布尔值和字符串各自的类型。`conflict(a, b, message)` 声明互斥键。`counts_as_operand(key)` 让该选项也能满足位置参数的最小数量要求。
- `--name=value`、`--name value`、`-n-2`、`-qn2` 都可以使用。合并短选项中第一个需要值的选项接收剩余部分。单独的 `-` 和负数字面量可用作位置参数。需要值的选项会拒绝空值及单独的 `--`。
- `--` 之后的内容默认作为位置参数。`tail = true` 时原样放入 `args.tail`。`CliType::Forward` 在接收一个值后立即转发剩余实参，适用于启动其他工具。

## 解析和查询

`cli.parse(&words)` 接收不含程序名的 `Vec<String>`。传入完整 argv 时用 `cli.parse(&words, 1)`。自行创建向量时添加 `std:collections` 依赖并导入 `std.collections`。需要在检查必填项前处理特殊命令时，先调用 `cli.scan(&words)`，再调用 `cli.validate(&parsed)`。

解析结果拥有自己的字符串，输入向量释放后仍可读取。借用的 `&str` 有效期受解析结果限制。

| 查询 | 结果 |
| --- | --- |
| `args.command` | 命令序号，根命令为 0 |
| `args.has(key)`、`args.index(key)` | 是否出现、最后一次在 `items` 中的位置 |
| `args.integer(key)`、`args.choice(key)` | `Option<i32>`、从零开始的候选词序号 `Option<usize>` |
| `args.text(key)`、`args.all(key)` | 最后一个值的 `Option<&str>`、所有出现过的原始值 `Vec<String>` |
| `args.value(key)` | `Option<CliValue>`，区分开关、文本、整数和候选项 |
| `args.items` | 顺序保留选项和位置参数，含键、选项序号、规范长名、原始值和解码值 |
| `args.operands`、`args.tail`、`args.tail_start` | 位置参数、转发参数、转发段在输入向量中的起始下标 |

## 生成文档和补全

`let spec = cli.schema();` 得到只读定义。`spec.check()` 可提前检查名称、范围和别名冲突。解析时也会自动检查。

| 调用 | 用途 |
| --- | --- |
| `spec.usage()`、`spec.help()` | 根命令用法和帮助，也可传入 `args.command` |
| `spec.find_command("paint")` | 按名称查找命令序号 |
| `spec.json()`、`spec.man()` | 全部命令的 JSON 和 roff 手册，传 `Some(index)` 只生成单个命令 |
| `spec.example(i)` | 第 i 个选项的参数向量，可交给 `cli.parse` 做回归测试 |
| `spec.completion("bash")` | 返回 `Result<String,String>`，另支持 `zsh`、`fish`、`powershell` |
| `cli.parsed_json(&args)` | 输出本次解析结果，第二个参数传 `false` 可省略转发段 |

补全脚本使用静态候选词。程序名、命令名和候选词中的脚本字符会触发错误。完整的子命令和多种键类型用法见 [SDK 客户端测试](../../tests/stdlib_cli.vyx)。

## 简单查询

`Args::all()`、`get()`、`iter()` 保留程序名。`Args::has("name")`、`value("name")`、`values("name")` 和 `positionals("--verbose -v")` 可以直接使用。简单查询按完整拼写匹配，允许 `--key=` 的空值，也不会拆分短选项。需要合并选项和参数类型检查时请使用上面的 schema。
