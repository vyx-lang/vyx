# std:orm

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_orm.vyx)

下例是模块内的函数片段。表映射使用 [std.serde](../serde/README.md) 派生，事务和连接由 [std.sqlite](../sqlite/README.md) 提供。

在项目中加入 `std:orm`、`std:sqlite`、`std:serde` 和 `std:collections`。在模块中导入这四个包。

```vyx
derive(Serialize, Deserialize)
struct Note { id: i64, body: String }

fn example(db: &Database) -> Result<Option<Note>,SqlError> {
    let notes = Table<Note>::new("notes", "id")?;
    let row = Note { id: 1, body: String::from("hello") };
    notes.create(db, &row)?;
    notes.insert(db, &row)?;
    let key = SqlValue::Integer(1);
    return notes.find(db, &key);
}
```

`create` 从样例序列化后的字段推断建表语句，使用单列主键。已有表不会自动迁移。字段名遵循 serde 的重命名与跳过规则。整数、浮点和文本对应 SQLite 标量，空值写入 NULL，布尔、嵌套值及超出有符号 64 位范围的整数以 JSON 字节存入 BLOB。空值样例用 BLOB 亲和性，不强制转换后续写入的标量。

`all` 读取全表，`filter(db, field, &value)` 按单列相等查询，也能匹配 NULL。`update` 按主键更新其余字段，`delete` 按主键删除。标识符统一引用，值使用预编译语句绑定。多次写入可放进 `Database.transaction`。复杂连接、索引和模式迁移使用 `std.sqlite`。
