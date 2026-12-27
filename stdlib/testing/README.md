# std:testing

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_testing.vyx)

用 `vyxc test` 运行测试目标，入口返回 `report.exit_code()` 后，CI 可根据程序退出码判断成败。

这个包用 Vyx 编写，依赖 `std:core` 的单调时钟、`std:collections` 的向量和 `std:algorithm` 的排序。测试与基准都编译成普通的 Vyx 程序。把下面的清单和第一个示例分别保存为 `Vyx.toml` 和 `tests.vyx`，运行 `vyxc test --target tests`。

```toml
[project]
name = "example"
default = "tests"

[dependencies]
testing = "std:testing"

[targets.tests]
test = true
sources = ["tests.vyx"]
deps = ["testing"]
```

## 编写测试并注入模拟实现

```vyx
module example;
use std.testing;

fn fetch_total(fetch: fn(i32) -> i32) -> i32 {
    return fetch(19) + fetch(2);
}

fn mock_test(t: &mut TestContext) -> void {
    var mock = Mock<i32,i32>::new([](value) { *value * 2 });
    let actual = fetch_total([&mut mock](key) { mock.call(key) });
    let expected = 42;
    t.assert_eq(&actual, &expected, "tests.vyx", 12);
    let first = 19;
    t.check(mock.called_times(2), "two requests");
    t.check(mock.called_at(0, &first), "first request");
}

fn main() -> i32 {
    var suite = TestSuite::new();
    suite.add("fetch/total", mock_test);
    suite.add("math/rounding", [](t) {
        t.assert_near(0.1 + 0.2, 0.3, 0.000001);
        t.assert_ne("left", "right");
    });
    let report = suite.run();
    report.print_summary();
    return report.exit_code();
}
```

`TestSuite.add` 注册具名函数或闭包，测试套件持有回调。闭包可以移入拥有型捕获，借用捕获需要静态寿命。每轮按注册顺序在调用线程依次运行测试，每次创建独立的 `TestContext`。用 `suite.run("fetch/", 3)` 只执行名称以 `fetch/` 开头的用例并重复三轮。默认执行全部用例一轮。回调捕获的状态会保留到下一轮。

`check(condition, message)`、`assert_eq(actual, expected)`、`assert_ne(actual, unwanted)` 和 `assert_near(actual, expected, tolerance)` 返回布尔结果。失败会记录到当前用例，后续语句继续运行。只有在前提成立时才能执行后续操作的测试，可写 `if (!t.check(valid, "valid input")) { return; }`。`fail(message)` 直接记录失败。相等和不等断言接受两个 `&str` 或两个实现 `Eq + Debug` 的同类型值的共享引用。近似相等断言使用有限的非负绝对误差。

各断言的最后两个可选参数是文件名和行号，需由调用方显式传入。省略时由用例名、轮次和检查序号定位。套件在当前进程执行，原生陷阱和 `panic` 仍会终止进程。

`Mock<A,R>` 按调用顺序保存参数，响应函数通过 `&A` 读取当前参数，无需复制载荷。多个参数可用元组或记录表示。可调用 `mock(arg)` 或 `mock.call(arg)`。参数检查包括 `called_times(n)`、`called_with(&value)` 和 `called_at(index, &value)`。后两项要求 `A: Eq`。`argument(index)` 返回 `Option<&A>`，借用结束后才能增删记录。`reset()` 释放历史参数，保留响应函数。`respond_with(fn)` 可替换响应函数，保留历史。

## 读取结果

`TestReport` 独立持有本次运行的结果。用 `len()`、`passed()`、`failed()` 和 `checks()` 读取统计，重复执行的每轮分开计数。用 `result(i)` 读取用例，再用 `failure(j)` 读取具体的失败。下标从零开始，轮次和检查序号从一开始。

| 接口 | 结果 |
| --- | --- |
| `exit_code()` | 全部通过为 0，存在失败为 1，筛选为空或重复零轮为 2 |
| `print_summary()` | 打印每轮结果、耗时、失败详情及统计 |
| `to_json()` | 返回含每次调用的检查数、纳秒耗时和所有失败的 JSON 字符串 |
| `to_junit("suite name")` | 返回 JUnit XML 字符串，按用例分组报告所有断言失败，时间以秒表示 |

## 基准测量

下面的程序可单独替换 `tests.vyx`。建议使用 `vyxc test --target tests -O2`，被测操作应留下可观察的结果，以免被优化器消去。

```vyx
module example;
use std.testing;

fn report(stats: BenchResult, calls: usize) -> i32 {
    stats.print_summary("increment");
    print("calls ${calls}\n");
    return 0;
}

fn main() -> i32 {
    var counter = 0usize;
    let result = benchmark([&mut counter]() { *counter += 1; }, 8, 30, 100, 10000);
    return match result {
        case Ok(stats) => report(stats, counter),
        case Err(error) => 1
    };
}
```

`benchmark(body, warmup, samples, iterations, min_sample_ns)` 默认预热 8 次，测量 20 批，每批 1 次，关闭校准。预热和校准调用不计入原始样本。指定非零的目标批次时长后，从 `iterations` 开始测量，未达标时将批量翻倍。下一次翻倍会超过 1,048,576 次时返回 `BenchError::CalibrationLimit`。样本数或批量为零、无法分配样本空间也会返回错误。

`BenchResult.sample_count()` 给出样本数，`iterations()` 给出校准后的批量。`sample_ns(i)` 按采样顺序读取整批耗时。`mean_ns()`、`median_ns()`、`p95_ns()`、`min_ns()`、`max_ns()` 均以每次操作的纳秒数表示，P95 取排序后秩为 `ceil(n × 0.95)` 的样本。`current.speedup(&baseline)` 返回基线均值除以当前均值，任一均值为零时返回 `None`。
