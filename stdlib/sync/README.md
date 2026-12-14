# std:sync · 线程、通道与作业图

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_sync.vyx)

在目标中添加 `std:sync` 依赖，源码导入 `use std.sync;`。详见[清单写法](../../docs/projects.md#第一个带依赖的项目)。

```vyx
module app;
use std.sync;

fn main() -> i32 {
    let (tx, rx) = channel::<i32>();
    tx.send(42);
    tx.close();
    return match rx.recv() { case Some(n) => n - 42, case None => 1 };
}
```

[通道](channel.vyx) 按 FIFO 顺序传递拥有型值。`channel` 创建无界通道，`bounded_channel(capacity)` 创建有界通道。`send` 在断开时交还未发送的值。接收方读完已关闭通道里的消息后得到 `None`。非阻塞操作使用 `try_send` 和 `try_recv`。

[线程](threads.vyx) 可用 `spawn` 启动，`join` 等待并取得结果。跨线程共享所有权用 [Arc](arc.vyx)，`downgrade` 生成 `WeakArc`，最后一个强引用释放后 `upgrade` 返回 `None`。对共享状态的修改使用[锁](locks.vyx)或[原子操作](atomic.vyx)。

[JobGraph](jobs.vyx) 用 `add` 或 `add_fallible` 登记工作。`depends_on(b, a)` 表示 a 成功后才可启动 b。`run(workers)` 等待整张图，`submit(workers)` 返回运行句柄，可稍后调用 `wait()`。详见[独立作业与依赖测试](../../tests/stdlib_jobs.vyx)。异步挂起与恢复见 [std:tasks](../tasks/README.md)。
