# std.time

`std.time` 提供高精度单调时钟，用于真实耗时测量。在项目的 `Vyx.toml` 中加入：

```toml
[dependencies]
time = "std:time"
```

并在使用它的目标 `deps` 中加入 `"time"`，源码示例：

```vyx
module app;
use std.time;

fn main() -> i32 {
    let started = monotonic_nanos();
    // 执行需要测量的工作
    let elapsed = elapsed_nanos(started);
    print("${elapsed} ns\n");
    return 0;
}
```

- `monotonic_nanos()` 返回起点未指定的单调纳秒时间戳，不是 UTC 或 Unix 时间。
- `elapsed_nanos(started)` 返回自给定单调时间戳以来的非负耗时（纳秒）。
- `std.core.Instant`、vyxc 原生构建驱动以及并行任务/缓存计时均使用同一套真实时钟后端。
- Windows 使用 `QueryPerformanceCounter`，POSIX 使用 `CLOCK_MONOTONIC`。时钟不可用时明确失败，不返回虚构时间。

日期、Unix 时间戳以及兼容的 `Duration`/`Instant` API 仍由 `std.core` 提供。
