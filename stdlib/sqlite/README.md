# std:sqlite

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_sqlite.vyx)

下例演示内存数据库和命名参数。需要模型映射时见 [std:orm](../orm/README.md)。

在项目中依赖 `std:sqlite` 并导入 `use std.sqlite;`。Windows 使用 Windows SDK 的 `winsqlite3`，其他已配置的目标链接 `sqlite3`。Android 需要提供目标 ABI 的 SQLite。

```vyx
fn example() -> Result<i64,SqlError> {
    let db = Database::memory()?;
    db.execute("CREATE TABLE note(id INTEGER PRIMARY KEY, body TEXT)")?;
    var stmt = db.prepare("INSERT INTO note(body) VALUES (:body)")?;
    let body = SqlValue::Text(String::from("你好"));
    stmt.bind_named(":body", &body)?;
    stmt.execute()?;
    return Ok(db.last_insert_id());
}
```

`Database::open(path)` 读写或创建文件，`open_readonly` 只读。连接与预编译语句都自动释放，语句借用连接。每次只接受一条 SQL，参数下标从 1 开始，未绑定参数在 SQLite 中为 NULL。`reset()` 清空全部绑定并允许重用。`query` 和 `all` 返回拥有数据的行向量，逐行读取用 `next()`。列下标从 0 开始。连接错误返回 `SqlError`。文本严格检查 UTF-8，允许参数包含零字节。任意二进制数据使用 `SqlValue::Blob`。

`db.transaction::<T>(work)` 使用 BEGIN IMMEDIATE，回调成功时提交，回调或提交失败时回滚。事务内请通过传入的连接执行 SQL，避免手工结束事务。测试见 `tests/stdlib_sqlite.vyx`。
