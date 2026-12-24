# std:sync · 线程、通道与作业图

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_sync.vyx)

在目标中添加 `std:sync` 依赖，源码导入 `use std.sync;`。详见[清单写法](../../docs/projects.md#第一个带依赖的项目)。

默认目标提供 Vyx 原生有界工作窃取线程池和作业图，不依赖 oneTBB。只使用 Arc、原子、锁和通道时，可写 `sync = { sdk = "std:sync", target = "portable" }`，使用无并行运行库的本地帧调度器。它没有线程、线程池和作业图接口。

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

## 跨线程类型检查

`where T: Send` 要求值可以转移到其他线程，`where T: Sync` 要求可以跨线程共享 `&T`。编译器递归检查记录、数组、枚举和元组。裸指针、`Rc` 和 `Weak` 不能直接跨线程传递。线程入口使用 `fn_once<'static, Send>`，作业图使用 `fn<'static, Send>`。闭包可直接传入，经过函数参数或返回值传递时要保留签名中的 `Send`。

| 传递的句柄 | 载荷要求 |
| --- | --- |
| `Arc<T>`、`WeakArc<T>`、`RwLock<T>`、`JobOutput<T>` | `T: Send + Sync` |
| `Mutex<T>`、`Sender<T>`、`Receiver<T>`、`Promise<T>`、`Future<T>` | `T: Send` |

不透明资源的定义模块可显式实现标记，例如 `impl Send for Handle {}`。这项声明由实现者负责，编译器无法验证原生句柄的内部同步或释放线程要求。见[线程类型测试](../../tests/stdlib_thread_types.vyx)。

## 原子与内存序

原子整数包括 `AtomicI32`、`AtomicU32`、`AtomicI64`、`AtomicU64`、`AtomicIsize` 和 `AtomicUsize`。`AtomicBool` 与 `AtomicPtr<T>` 支持相同的读、写、交换和比较交换操作。只有整数支持回绕的 `fetch_add`、`fetch_sub`。克隆的句柄共享同一个原子单元。`AtomicPtr<T>` 只管理指针值，载荷的存活和回收由调用方负责。

| 操作 | 允许的 `MemoryOrder` |
| --- | --- |
| `load(order)` | `Relaxed`、`Acquire`、`SeqCst` |
| `store(value, order)` | `Relaxed`、`Release`、`SeqCst` |
| `exchange`、`fetch_add`、`fetch_sub`、`compare_exchange` 成功路径 | 上述各项与 `AcqRel` |
| `compare_exchange` 失败路径 | 只读，顺序不得强于成功路径的读取部分 |
| `fence(order)` | `Acquire`、`Release`、`AcqRel`、`SeqCst` |

省略内存序时使用 `SeqCst`。`compare_exchange(old, next, success, failure)` 在成功时交还 `Ok(old)`，失败时交还 `Err(actual)`。只给成功序时，`Release` 对应失败序 `Relaxed`，`AcqRel` 对应 `Acquire`，其他情况沿用成功序。无效的动态内存序会触发 panic。跨线程发布及争用示例见[原子测试](../../tests/stdlib_orders.vyx)。

## 锁与作业图

`Mutex.lock()`、`RwLock.read()`、`RwLock.write()` 返回持有锁的守卫。用 `*guard`、`guard.get()` 或写守卫的 `get_mut()` 访问载荷。离开作用域时自动解锁。对应的 `try_lock()`、`try_read()`、`try_write()` 返回 `Option`。回调接口仍然可用。避免持锁等待另一个需要该锁的任务。

普通同步线程和显式同步 TaskPool 回调可以调用阻塞 API；语言级 async 帧不能通过同步调用链保留栈并挂起。使用下面的异步接口（同时导入 `std.tasks` 和 `std.sync`）。每次尝试失败后订阅进度事件，实际让出堆帧，不消耗一个线程等候。

| 异步操作 | 调用 |
| --- | --- |
| 通道 | `await receive_async(receiver)`、`await send_async(sender, value)` |
| 互斥锁、读写锁 | `await lock_async(mutex)`、`await read_lock_async(rw)`、`await write_lock_async(rw)` |
| 信号量、屏障 | `await acquire_async(semaphore)`、`await barrier_async(barrier)` |
| 线程、作业图（默认目标） | `await join_async(worker)`、`await wait_graph_async(run)` |

这些入口消费可克隆的同步句柄；若需要继续使用原对象，传入 `clone()`。未完成的异步 barrier 到达和排队写锁在取消时撤销登记；线程或作业图的等待取消时请求其取消并释放等待所有权。同步 `JoinHandle` 的 `ready`、`wait_timeout`、`abort` 和 `join` 保留独立的同步语义。

[JobGraph](jobs.vyx) 用 `add` 或 `add_fallible` 登记工作。`depends_on(b, a)` 表示 a 成功后才可启动 b。`run(workers)` 等待整张图，`submit(workers)` 返回运行句柄，可稍后调用 `wait()`。详见[独立作业与依赖测试](../../tests/stdlib_jobs.vyx)。异步挂起与恢复见 [std:tasks](../tasks/README.md)。

`let a = graph.add_value([]() { 40 });` 发布单次写入的结果。`let b = graph.then(&a, [](n: &i32) { *n + 2 });` 添加依赖并借用该结果。多个后继可共享同一份数据。`b.get()` 在发布前返回 `None`，之后可借用结果，输出句柄可比运行句柄活得更久。`JobRun` 也提供 `ready()`、`wait_timeout(ms)` 和 `abort()`。取消后跳过尚未开始的回调，已开始的回调正常结束，最终返回 `Err(JobError::Cancelled)`。参见[跨线程和协程测试](../../tests/stdlib_cooperative.vyx)。

## 显式释放等待端

`JoinHandle.detach()` 和 `JobRun.detach()` 不等待尚未完成的工作；`abort_and_detach()` 同时请求取消。工作端一直持有捕获、结果或图节点，直至原生完成通知后安全回收。默认析构仍保持汇合语义。已启动的线程闭包可通过 `thread_cancelled()`，作业回调可通过 `job_cancelled()` 查询取消并主动返回。任意外部阻塞调用可能无法立即退出；强制杀死共享进程中的原生执行线程会跳过析构并可能永久锁死，运行库不提供这个不安全保证。

## 裸 WebAssembly 的串行线程池与作业图

```toml
[dependencies]
sync = { sdk = "std:sync", target = "serial_jobs" }
```

在无 OS、无宿主导入的 wasm32 上，`serial_jobs` 提供相同的 `JobGraph`、依赖检查、类型化输出和失败传播，也复用 `ThreadPool`、`spawn`、`JoinHandle` 的接口和结果所有权。所有作业同步执行、返回时已完成，`available_parallelism()` 为 1，`ThreadPool::new(n)` 的 n>0 仅验证参数，不能产生额外线程。因没有待运行的线程，完成句柄不能取消，仍可 join 或 detach。没有后台线程、真正并行执行或阻塞式协程。该目标自带单线程线性内存分配器，不能与共享内存线程配置混用。使用 `build.web.serial_jobs` 验收无宿主导入、依赖图及反复分配释放。
