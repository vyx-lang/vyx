# std:algorithm · 排序、查找与归约

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_algorithm.vyx)

在目标中添加 `std:algorithm` 依赖，源码导入 `use std.algorithm;`。详见[清单写法](../../docs/projects.md#第一个带依赖的项目)。

```vyx
module app;
use std.algorithm;

fn main() -> i32 {
    var data = [4, 1, 7, 4];
    sort(&mut data);
    let key = 4;
    let left = lower_bound(&data, &key);
    let right = upper_bound(&data, &key);
    if (left == 1 && right == 3) { return 0; }
    return 1;
}
```

[排序和查找](ordering.vyx) 接收实现 `RandomAccess` 的序列。`sort` 就地排序，使用内省排序，分区深度达到上限时转为堆排序。相同键的相对顺序没有保证。`sort_by` 接受返回负数、零、正数的比较函数。

二分查找要求输入已按相同比较规则排序。`lower_bound` 和 `upper_bound` 返回相等区间的两个端点，`binary_search` 返回 `Option<usize>`。自定义顺序对应 `*_by` 版本。

[迭代算法](iteration.vyx) 直接接收迭代器。`fold` 使用显式初值，空序列的 `reduce` 返回 `None`。`map`、`filter` 和 `collect` 生成 `Vec`。需要保留原容器时传入 `(&items).iter()`，可参考[借用归约示例](../../tests/stdlib_borrow_iter.vyx)。
