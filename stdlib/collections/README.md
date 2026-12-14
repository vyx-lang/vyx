# std:collections · 容器与借用迭代

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_borrow_iter.vyx)

在目标中添加 `std:collections` 依赖，源码导入 `use std.collections;`。详见[清单写法](../../docs/projects.md#第一个带依赖的项目)。

```vyx
module app;
use std.collections;

fn main() -> i32 {
    var v = Vec<i32>::new();
    v.push(10);
    v.push(20);
    for x in &mut v { *x += 1; }
    v.push(10);
    var sum = 0;
    for x in &v { sum += *x; }
    return sum - 42;
}
```

`for x in &v` 取得共享借用，`for x in &mut v` 取得可写借用，`for x in v` 则消耗容器。迭代期间不能扩容或移除元素。字典迭代只允许修改值，集合中的元素和字典的键保持只读。要改变键，应移除后再插入。

| 需求 | 类型与操作 |
| --- | --- |
| 末尾追加和随机访问 | [Vec](vec.vyx) 的 `push`、`pop`、`at` 和 `at_mut`。已知大小时可用 `with_capacity` |
| 后进先出、先进先出、双端操作 | [Stack](stack.vyx)、[Queue](queue.vyx) 使用 `push` 与 `pop`，[Deque](deque.vyx) 可从两端插入和弹出 |
| 哈希查找 | [Dict](dict.vyx) 的 `get(&key)` 借用值，`insert(key, value)` 与 `remove(&key)` 返回旧值的 `Option`。[Set](set.vyx) 提供集合运算 |
| 按键排序 | [BTreeMap](btree.vyx) 和 [BTreeSet](btree_set.vyx) 的[有序操作](../../tests/stdlib_btree.vyx) |
| 优先队列或稠密位集合 | [BinaryHeap](binary_heap.vyx)、[BitSet](bitset.vyx) |
| 不移交存储的子区间 | [Slice 和 SliceMut](slices.vyx)，参见[切片用例](../../tests/stdlib_slices.vyx) |

另见[字典用例](../../tests/stdlib_dict.vyx)、[容器所有权用例](../../tests/stdlib_containers.vyx)和[算法](../algorithm/README.md)。
