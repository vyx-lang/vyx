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
| [环境与进程](process.vyx) | `get_env` 区分变量未定义与系统错误。`Process::spawn` 创建子进程，`try_wait` 轮询，`wait` 等待退出，`ExitStatus.success()` 判断结果，`kill` 强制终止持有的子进程 |

异步文件 API 把可能阻塞的路径打开和文件传输放到独立的有界 `spawn_blocking` 工作池，调用者在无栈帧中等待完成，不占用普通异步执行线程。Windows 使用重叠 I/O 的事件通知；Linux、macOS 和 FreeBSD 在最多四个辅助线程上等待 `aio_suspend`，最后一个异步文件关闭后这些线程退出；Android 用内核 AIO 的 `eventfd` 完成通知。

取消请求会在分块之间停止后续传输。已发出的请求会先完成或由关闭路径取消并回收，然后才能释放缓冲区。取消写入不会回滚已写入的内容。打开和关闭文件仍是同步操作。参见[并发读写和取消测试](../../tests/stdlib_async_files.vyx)。

对于不透明、必须允许硬取消的程序，把工作放在独立子进程，交由 `wait_isolated_async(process)` 等待。任务的 `abort()` 或 `abort_and_detach()` 会强制终止并回收这个拥有的子进程，即使异步等待尚未开始。同步调用者普通丢弃句柄仍不主动请求取消；异步帧的析构会请求取消并移交清理。普通 `wait_async` 不会替调用者杀进程。内核若不能立即结束子进程（例如不可中断的内核等待），`wait_result()` 仍须等待实际退出；调用端需要立即返回可用 `abort_and_detach()`。此策略不强杀本进程的线程，也不保证清理子进程自己的文件写入、外部事务或它另外启动的后代进程。

需要显式构造字节向量时再加入 [std:collections](../collections/README.md)。解析程序参数可直接用 [std:args](../args/README.md)。
