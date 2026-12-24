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
| 在当前线程交替执行 | `async fn` 留在创建线程。`yieldNow()` 或 `await delay(0)` 主动让出，`await delay(ms)` 等待定时器 |
| 将任务交给工作线程 | `parallel async fn` 或 `spawn_parallel` 提交至所选并行后端。普通任务开始后在同一个工作线程恢复 |
| 隔离不透明的 OS/FFI 阻塞 | `parallel blocking async fn` 或 `spawn_blocking` 使用独立的有界原生工作池，不占普通异步 arena 的执行槽；仍不能强制杀死已经阻塞的调用 |
| 控制并行度 | `TaskPool::new(n)` 创建任务池，用 `pool.spawn(work)` 提交 |
| 由另一方交付结果 | `promise::<T>()` 返回 `Promise<T>` 和 `Future<T>`，等待端接收 `Option<T>` |

`await` 消费任务句柄并取回结果。借用实参必须具有静态寿命。普通任务在所属线程上恢复，`prioritize()` 将本地任务提高到优先队列。两个队列都有工作时，最多连续调度八次优先任务。`delay` 只保存截止时间，等待时挂起调用者，每个定时器无需独立任务栈。

## 跨线程传递

并行入口接收 `fn_once<'static, Send>() -> T`，返回值 `T` 也要满足 `Send`。手工实现 `Send` 或 `Sync` 须用 `@[thread_contract("安全不变量")]` 说明外部资源的安全前提；结构推导不需要显式契约。`parallel async fn` 检查参数和结果。普通 `async fn` 可以在创建线程内持有 `Rc`。

需要把并行任务交给其他线程等待时，调用 `task.try_transfer()`。成功时移动 `Ok(remote)` 中的 `RemoteTask<T>`，在接收端用 `remote.into_task()` 取回等待句柄。本地任务返回 `Err(task)`，调用方仍拥有原句柄。句柄转移不会改变任务栈所在的线程。见[跨线程等待示例](../../tests/stdlib_parallel_tasks.vyx)。

## 普通异步函数的自动无栈状态机（原生 SDK 后端）

普通 `async fn` 中能显式识别的 `await`、`yieldNow()`、`sleepMillis(ms)` 与循环检查点可由编译器自动降低为堆上的状态机。编译器保留局部变量及其析构标记，在每次恢复之间不保留平台协程栈。当前帧仍由创建线程的本地调度器拥有。

```vyx
async fn count() -> i32 {
    let label = String::from("owned");
    var result = 0;
    while (result < 42) {
        await delay(1);
        result += 1;
    }
    return if (label == "owned") { result } else { 0 };
}
```

编译器在帧函数的循环入口自动插入有限预算检查点（每次调度最多消耗 128 个检查点再让出），不必手工给长循环添加 `yieldNow()`。预算按检查点而非指令或时间计数；单次循环中的长同步调用不会被任意中断。

旧的同步锁、通道、网络阻塞 API 和静态初始化仍有兼容的平台栈式协程路径；尚未把任意同步调用链转换成可挂起状态机。自定义函数若会经过不透明的同步调用链等待（如 FIFO 文件 I/O），显式声明 `blocking async fn`，即可保持原栈式执行语义，避免阻塞本地堆帧调度器。未识别的深层同步等待不能视为无栈挂起点。自动生成覆盖符合上述安全点条件的原生普通及并行异步任务；并行帧在所选工作线程自身的调度队列上执行，不另建平台协程栈，也不迁移内部非 Send 局部。DCI 跨模块异常展开未采用该后端；裸 wasm32 可选下述单线程状态机目标。独立的可迁移 `spawn_stackless` 步骤 API 仍用于工作窃取。见[编译器无栈、预算及安全取消测试](../../tests/stdlib_auto_frame.vyx)。

## 允许跨 worker 迁移的编译器帧

如果不要求特定工作线程，可声明 `movable parallel async fn`。编译器要求参数、返回及独立 `yieldNow();` 处仍活跃的局部值满足 `Send`；非 Send 局部必须在让出之前离开作用域。运行时在获准的显式让出点将同一堆帧重交工作队列，而不是复制或迁移原生栈。

```vyx
movable parallel async fn work(n: i32) -> i32 {
    var value = n;
    yieldNow();
    return value + 2;
}
```

仅在普通语句作用域内独立的 `yieldNow();` 处提供迁移机会（不会在表达式中保留未经检查的其他操作数），实际调度不保证更换线程；普通并行任务、等待中的任务、循环预算检查点仍保留原工作线程。应避免不透明的线程局部 FFI 状态，显式线程安全契约仍是作者的责任。

## 显式无栈状态机（原生 SDK 后端）

`spawn_stackless(initial, step)` 为显式可迁移状态机提供独立的有界工作窃取池，状态和回调均需满足 `Send`。每次调用普通工作线程上的 `step(state)` 只执行一小步，返回 `PollStep::Again(new_state)` 将完整的状态交还队列，或以 `PollStep::Ready(result)` 完成。回调退出时不保留栈帧；后续一步可以由另一线程窃取。步骤不得阻塞，不调用栈式 `await` 或线程阻塞 I/O。

```vyx
let task = spawn_stackless(0, [](n: i32) -> PollStep<i32,i32> {
    if (n == 42) { return PollStep::Ready(n); }
    return PollStep::Again(n + 1);
});
let answer = task.wait();
```

`StacklessTask` 支持 `ready`、`wait_timeout`、`wait_result`、`abort`、`detach` 和 `abort_and_detach`。取消在两步间生效，完成或取消后清理状态和捕获。显式步骤和编译器自动本地帧分别拥有自己的调度协议；旧栈式协程的运行中栈不可迁移。

## 等待、取消和作用域

| 接口 | 结果 |
| --- | --- |
| `task.wait_timeout(ms)` | 在时限内完成返回 `true`。保留句柄，零毫秒只检查状态 |
| `timeout(task, ms)` | 完成时返回 `Ok(task.wait_result())`，超时返回 `Err(task)`，可继续等待或取消 |
| `select(&a, &b)` | 等待任一任务完成，返回 `TaskChoice::First` 或 `Second`。同时就绪时先选第一个。两份句柄都保留 |
| `select_timeout(&a, &b, ms)` | 到期仍未完成时返回 `TaskChoice::Timeout` |
| `task.abort()` | 首次成功请求取消返回 `true`。排队中的任务跳过入口并释放参数。运行中的任务可用 `cancelled()` 检查 |
| `task.wait_result()` | 等到清理完成，返回 `Ok(value)`、`Err(TaskError::Cancelled)` 或 `Err(TaskError::MissingResult)` |
| `join_all(tasks)` | 消费 `Vec<Task<T>>`，按提交顺序交还 `Vec<Result<T,TaskError>>` |

取消是安全点式的。自动无栈帧在 `await`、`yieldNow()`、`sleepMillis` 及循环检查点收到请求时，通过正常所有权清理路径退出，局部对象和延迟析构仍执行，不发布未初始化的结果。等待本地子任务时取消会先请求子任务清理。兼容栈式任务仍需协作检查 `cancelled()`，等待锁或通道仍需满足相应条件，外部阻塞调用会占用执行线程，任意原生调用不能强杀。可能取消的任务请用 `wait_result()`。`await task` 和 `task.wait()` 要求有结果，取不到值会触发 panic。

`TaskGroup<T>::new()` 创建任务组，`add(task)` 加入已调度的任务。`wait()` 等待全部结果，`abort()` 通知所有子任务。组离开作用域时先通知全部子任务再逐个回收。默认丢弃任务句柄仍保持等待完成的结构化语义，丢弃定时器可直接回收。对不需要结果的本地或并行已调度任务，`task.detach()` 消费句柄并立即返回 `Ok(())`，之后由本地 executor 或并行生产者完成并清理结果；`task.abort_and_detach()` 还会请求取消。脱离本地句柄不会新建后台线程，只有本地 executor 继续被驱动时任务才会进展；需要独立后台进度时使用并行任务。定时器仍返回 `Err(task)`，原句柄仍在。若需要类似 Rust JoinHandle 的丢弃即分离语义，先用 `task.into_background()` 取得 `BackgroundTask<T>`，保留 `ready/wait_timeout/abort/wait_result/wait`，其默认析构不等待。示例见[任务控制测试](../../tests/stdlib_task_control.vyx)。

`Promise.clone()` 增加一个生产端。多个生产端竞争时首个 `try_resolve(value)` 返回 `Ok(())`，其余得到 `Err(value)`。所有生产端都放弃后，`await future` 返回 `None`；自动无栈消费任务被取消时则在等待安全点退出，兼容路径仍可从取消等待返回 `None`。`future.wait_timeout(ms)` 保留消费端。

## 裸 WebAssembly 的单线程异步状态机

```toml
[dependencies]
scheduler = { sdk = "std:tasks", target = "serial" }
```

独立 `wasm32-unknown-unknown` 目标也降低普通 `async fn` 的所有权检查后的堆帧，支持本地 Task/Future/Promise、延迟、取消、安全点预算和 detach，不依赖原生 fiber 或宿主导入。此环境没有真实 OS 线程或时钟，同步等待在就绪队列空时推进逻辑时间至最近定时器，`delay(ms)` 因而不是现实毫秒睡眠。若由宿主主动调度，可导出 `vyx_wasm_async_step(now_ms)`、`vyx_wasm_async_next_deadline()` 与 `vyx_wasm_async_time()`：step 只推进至宿主传入的时间并执行一个就绪 poll，不自行跳到未来。宿主需持有或分离任务，再按实际时钟调用 step。仍无宿主 imports、无 Worker 并行。`parallel`、`movable`、`blocking async` 及原生同步阻塞 API 不属于裸 Wasm 执行语义。见[无宿主 Wasm 异步验收](../../tests/web/async.vyx)。

## 部署

只需要本地任务和[协作同步](../sync/README.md)时，以下依赖组合无需为目标部署并行共享库。仍需提供目标平台的 Vyx 异步运行库。相关测试见[本地同步](../../tests/stdlib_local_sync.vyx)、[本地任务](../../tests/stdlib_tasks.vyx)和[并行任务](../../tests/stdlib_parallel_tasks.vyx)。

```toml
[dependencies]
scheduler = { sdk = "std:tasks", target = "local" }
sync = { sdk = "std:sync", target = "portable" }
```

需要并行但不希望随应用部署并行共享库时，在 Windows、Linux、macOS、FreeBSD 或 Android 上把任务依赖改为：
```toml
[dependencies]
scheduler = { sdk = "std:tasks", target = "portable" }
```
同样可以使用 `TaskPool`、`spawn_parallel` 和 `parallel async fn`。此配置按需启动操作系统线程，每个池同时最多有 `n` 个调度线程。一个线程可连续执行多份工作，队列排空且已接手的协程结束后退出；已启动的协程不会跨线程迁移。默认 `sdk:parallel` 及作业图也已改用原生 C++ 有界线程池，不链接 oneTBB。其尚未运行的回调采用工作窃取，已运行的 Vyx 协程仍绑定当前线程。可用[并行客户端测试](../../tests/portable_tasks.py)单独验证应用的构建和运行。

默认的 Windows、Linux、macOS、FreeBSD 项目配置仍链接 `sdk:parallel`。Android 通过 [动态加载入口](platform/tbb_dynamic.vyx) 取得并行后端，交叉编译示例见 [Android 验收](../../tests/android_async.py)。
