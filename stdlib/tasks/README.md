# std:tasks · 异步任务

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_parallel_tasks.vyx)

在目标中添加 `std:tasks` 依赖，源码导入 `use std.tasks;`。详见[清单写法](../../docs/projects.md#第一个带依赖的项目)。

```vyx
module app;
use std.tasks;

parallel async fn count(text: String) -> usize {
    await delay(1);
    return text.len();
}

fn main() -> i32 {
    let pending = count(String::from("vyx"));
    let size = await pending;
    if (size == 3) { return 0; }
    return 1;
}
```

| 场景 | 接口和调度 |
| --- | --- |
| 在当前线程交替执行 | `async fn` 创建的任务留在创建线程。`yieldNow()` 主动让出，`await delay(ms)` 等待定时器。同步阻塞会阻塞此线程 |
| 将任务交给工作线程 | `parallel async fn` 或 `spawn_parallel` 提交至 oneTBB。任务开始后在同一个工作线程恢复 |
| 控制并行度 | `TaskPool::new(n)` 创建任务池，用 `pool.spawn(work)` 提交 |
| 由另一方交付结果 | `promise::<T>()` 返回 `Promise<T>` 和 `Future<T>`，等待端接收 `Option<T>` |

`await` 消费任务句柄并取回结果。丢弃任务句柄也会等待完成。借用实参必须具有静态寿命，跨线程传递须符合并行任务的类型约束。相关测试见[本地任务](../../tests/stdlib_tasks.vyx)和[并行任务](../../tests/stdlib_parallel_tasks.vyx)。

Windows、Linux、macOS、FreeBSD 的项目配置链接 `sdk:parallel`。Android 通过 [动态加载入口](platform/tbb_dynamic.vyx) 取得并行后端，交叉编译示例见 [Android 验收](../../tests/android_async.py)。
