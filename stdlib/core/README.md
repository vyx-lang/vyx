# std:core · 智能指针、时间、随机数、UUID 与 URL

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_core_values.vyx)

项目依赖 `core = "std:core"`，源码用 `use std.core;`。所有示例中的 `?` 将错误交给调用者。

## 智能指针

[Pointer.vyx](Pointer.vyx) 中的 `Box<T>::new(value)` 独占堆对象，`into_inner()` 移出载荷。`Rc<T>` 用于单线程共享所有权，`clone()` 增加强引用，`downgrade()` 生成 `Weak<T>`。最后一个强引用释放后，`upgrade()` 返回 `None`。跨线程共享使用 [std.sync 的 Arc 和 WeakArc](../sync/README.md)。见[析构与借用测试](../../tests/stdlib_pointer.vyx)。

内建 `str` 和默认导入的 `String` 见[字符串与切片](../README.md#字符串与切片)。

## 时间

`Time::now()` 读取系统时间。用 `from_unix_seconds`、`from_unix_millis` 或 `from_unix_nanos` 创建时间点。对应的 `unix_seconds()`、`unix_millis()`、`unix_nanos()` 返回 `i128`，纪元以前的时间向下取整。系统时间可能回拨。时间差为负或超出 `Duration` 范围时，`later.duration_since(earlier)` 返回 `None`。

```vyx
fn utc(text: &str) -> Result<String,TimeError> {
    let t = Time::parse_rfc3339(text)?;
    return t.to_rfc3339();
}
```

时间文本支持公历 0001 至 9999 年、UTC 或显式时区偏移、最多九位小数，不接受闰秒。输出统一为 UTC，省去小数末尾的零。测耗时用 `let start = Instant::now();` 和 `start.elapsed()`。单调时钟逆序相减得到零。`Duration` 以 `u64` 纳秒存储，构造时溢出会中止，`checked_add` 与 `checked_sub` 溢出时返回 `None`。`sleep(Duration::from_millis(10))` 复用运行库的等待机制，有不足一毫秒的部分向上取整。

## 随机数与 UUID

`Random::bytes(n)` 创建字节向量，`Random::fill(&mut bytes)` 填充现有长度。Windows 使用 BCrypt，Linux 使用 getrandom，Android、macOS 和 FreeBSD 使用 arc4random_buf。如果随机源报错，请丢弃可能部分写入的内容。`Random::range(start,end)` 用拒绝采样在左闭右开区间取整数，空区间报错。`Random::unit()` 返回 [0,1) 的浮点数。需要确定性测试时用 `Rng::seeded(seed)`，其 SplitMix64 序列不可用于密钥或令牌。

```vyx
fn request_id() -> Result<String,RandomError> {
    let id = UUID::v7()?;
    return Ok(id.to_string());
}
```

`UUID::v4()` 和 `UUID::v7()` 都使用系统随机数。v7 的高 48 位是 Unix 毫秒，进程在同一毫秒生成的值没有递增保证。`v7_at(time)` 可显式指定时间，`timestamp()` 只在版本和变体正确时还原时间。可用 `bytes()` 与 `from_bytes` 传递 16 字节值。`UUID::parse` 接受大小写十六进制和固定的 8-4-4-4-12 分组，输出使用小写。

## URL

```vyx
fn search_key(text: &str) -> Result<Option<String>,URLError> {
    let base = URL::parse(text)?;
    let next = base.resolve("../find?q=%E7%95%8C")?;
    return next.query_param("q");
}
```

`URL::parse` 要求绝对地址。对象拥有序列化文本，`as_str()`、`scheme()`、`authority()`、`host()`、`path()`、`query()`、`fragment()` 借用这个对象。协议名转为小写，主机名保留原拼写。IPv6 地址在输入中需要方括号，`host()` 去掉括号。`port()` 只读显式端口，`effective_port()` 还识别 HTTP、HTTPS、WS 和 WSS 的默认值。查询和片段区分缺失与空字符串。

`URL::encode` 编码单个组件，`URL::decode` 验证转义与 UTF-8。查询按未转义的 `&` 与首个 `=` 分隔，`query_param` 返回首个同名参数，保留加号。相对地址合并只处理字面量的点段。解析面向 URI，允许路径与查询中的 UTF-8，国际化域名须先转为 ASCII。没有浏览器的地址纠错、IDNA 转换或 DNS 解析。
