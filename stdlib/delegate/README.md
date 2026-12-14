# std:delegate · 单播与多播

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_delegate.vyx)

在目标中添加 `std:delegate` 依赖，源码导入 `use std.delegate;`。详见[清单写法](../../docs/projects.md#第一个带依赖的项目)。

```vyx
module app;
use std.delegate;

fn main() -> i32 {
    let offset = 2;
    let add = Delegate<i32, i32>::bind([offset](n: i32) { n + offset });
    var changes = Event<i32>::new();
    let listener = changes.subscribe([](n) { print("${n}\n"); });
    changes.emit(add(40));
    changes.unsubscribe(listener);
    changes.emit(0);
    return 0;
}
```

[Delegate<R, Args...>](delegate.vyx) 持有可重复调用的目标，第一项为返回类型，可以直接调用委托。闭包按捕获方式复制、移动或借用环境。

[Event<Args...>](events.vyx) 同步按注册顺序调用监听器。`subscribe` 返回订阅令牌，`unsubscribe` 成功移除时返回 `true`。`clear` 和事件析构会释放仍注册的回调。

多播参数需要能复制或克隆，最后一位监听器接收原值。只有一个接收者且载荷只能移动时用 `try_emit_one`。如果订阅数不等于一，返回的 `Some` 包含原参数元组。
