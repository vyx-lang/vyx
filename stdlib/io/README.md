# std:io · 文件、路径与进程

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_io.vyx)

在[项目](../../docs/projects.md#第一个带依赖的项目)中添加 `std:io`，导入 `use std.io;`。以下程序在项目工作目录读取清单，成功时打印字节长度。

```vyx
module app;
use std.io;

fn report(text: String) -> i32 {
    print("${text.len()}\n");
    return 0;
}

fn main() -> i32 {
    let result = read_text("Vyx.toml");
    return match result {
        case Ok(text) => report(text),
        case Err(_) => 1,
    };
}
```

| 场景 | 入口 |
| --- | --- |
| [整文件读写](files.vyx) | `read_text` 返回 UTF-8 `String`，`read_file` 返回 `Vec<u8>`。`write_text`、`write_file` 借用输入 |
| [路径](path.vyx)与目录 | `Path::new`、`current_dir`、`read_dir`、`metadata`，逐项读取可用 `Directory::open` |
| [异步文件](async.vyx) | `read_text_async`、`write_text_async`、`read_file_async`、`write_file_async` 接收拥有型路径和数据。用 `await` 取得 `Result` |
| [环境与进程](process.vyx) | `get_env` 区分变量未定义与系统错误。`Process::spawn` 创建子进程，`try_wait` 轮询，`wait` 等待退出，`ExitStatus.success()` 判断结果 |

需要显式构造字节向量时再加入 [std:collections](../collections/README.md)。解析程序参数可直接用 [std:args](../args/README.md)。
