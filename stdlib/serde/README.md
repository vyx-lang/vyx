# std:serde · 结构化数据

[包索引](../README.md) · [项目清单](Vyx.toml) · [派生用例](../../tests/stdlib_serde_derive.vyx) · [格式用例](../../tests/stdlib_serde.vyx)

在目标中添加 `std:serde` 并导入 `std.serde`。已知数据结构时，JSON 和 TOML 可以直接读写实现 `Serialize` 和 `Deserialize` 的类型。下例将 JSON 中的 `id` 读入 `revision` 字段，再通过 TOML 往返验证。

```vyx
module app;
use std.serde;

#[derive(Serialize, Deserialize)]
struct Config {
    @[serde(rename = "id")] revision: i32,
    @[serde(default = 3)] retries: i32,
    @[serde(skip)] cached: bool,
}

fn check() -> Result<bool, SerdeError> {
    let config = json_from_str::<Config>("{\"id\":42}")?;
    let text = toml_to_string(&config)?;
    let copy = toml_from_str::<Config>(text.as_str())?;
    return Ok(copy.revision == 42 && copy.retries == 3 && !copy.cached);
}

fn main() -> i32 {
    return match check() { case Ok(yes) => if (yes) { 0 } else { 1 }, case Err(_) => 2 };
}
```

`rename` 可以用于字段和枚举变体。`default` 在缺字段时取默认值，`skip` 跳过读写并在读取时补默认值。派生还支持泛型记录、携带载荷的枚举和嵌套 `Vec`、`Option`，详见[完整模型](../../tests/stdlib_serde_model.vyx)。使用 `Vec` 时加入 [std:collections](../collections/README.md)。

| 表示 | 解码 | 编码 |
| --- | --- | --- |
| [类型化值](typed.vyx) | `json_from_str::<T>`、`toml_from_str::<T>` | `json_to_string`、`toml_to_string` |
| [Value](value.vyx) | `json_decode`、`toml_decode`、`yaml_decode`、`ini_decode` | `json_encode`、`toml_encode`、`yaml_encode`、`ini_encode` |
| [Csv](csv.vyx) | `csv_decode` | `csv_encode` |

`Value.get(key)`、`Value.at(index)` 借用原文档。`SerdeError.kind` 区分缺少字段、类型不匹配和数值越界等错误，`offset` 在可定位时给出零基字节偏移。JSON、TOML 和 YAML 依赖随包构建的 [cJSON](vendor/cjson/UPSTREAM.txt)、[tomlc17](vendor/tomlc17/UPSTREAM.txt) 和 [libyaml](vendor/libyaml/UPSTREAM.txt)。
