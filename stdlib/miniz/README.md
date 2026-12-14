# std:miniz

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_miniz.vyx)

提供 zlib、裸 DEFLATE、CRC-32、Adler-32 和内存 ZIP 读写。随包编译 [miniz 3.1.2](https://github.com/richgel999/miniz/releases/tag/3.1.2) 合并版，Vyx 直接调用它的 C API。构建不需要另装 zlib、动态库或脚本工具。源码、许可证、发行包校验值位于 [vendor/miniz](vendor/miniz/UPSTREAM.txt)。

将以下两段保存为 `Vyx.toml` 和 `main.vyx`，执行 `vyxc run`。示例在内存中压缩文本、写入 ZIP 再取出。

```toml
[project]
name = "compression"
default = "app"

[dependencies]
collections = "std:collections"
miniz = "std:miniz"

[targets.app]
kind = "exe"
sources = ["main.vyx"]
deps = ["collections", "miniz"]
```

```vyx
module app;
use std.collections;
use std.miniz;

fn example() -> Result<String,MinizError> {
    let original = String::from("你好，Vyx").into_bytes();
    let stream = compress(&original)?;
    let plain = decompress(&stream, 1024)?;

    var writer = ZipWriter::new()?;
    writer.add_directory("示例")?;
    writer.add("示例/message.txt", &plain)?;
    let archive = writer.finish()?;

    var reader = ZipReader::open(&archive)?;
    let text = reader.read("示例/message.txt", 1024)?;
    return match String::from_utf8(text) {
        case Ok(s) => Ok(s),
        case Err(_) => Err(MinizError::InvalidData),
    };
}

fn main() -> i32 {
    let result = match example() { case Ok(s) => s, case Err(_) => String::new(), };
    if (result.is_empty()) { return 1; }
    print(result.as_str());
    return 0;
}
```

## 字节流

| 函数 | 行为 |
| --- | --- |
| `compress(&data, level)`、`decompress(&data, limit)` | zlib 帧，包含 Adler-32 校验 |
| `deflate(&data, level)`、`inflate(&data, limit)` | 裸 DEFLATE，无内置校验和 |
| `crc32(&data)`、`adler32(&data)` | 返回 `u32` 校验值 |

输入为借用的 `Vec<u8>`，允许任意二进制内容。压缩和解压均返回 `Result<Vec<u8>,MinizError>`。压缩等级为 `0..=10`，默认 6，0 表示存储。解压只接受一个完整的流，拒绝损坏、截断和末尾多余字节。裸 DEFLATE 的位翻转有可能产生另一个合法流，需校验完整性时可选 zlib。

解压和单个 ZIP 条目的 `limit` 按输出字节数计，默认 64 MiB。流式解码在追加每个块前检查额度，ZIP 在为条目分配输出前检查大小。超限返回 `MinizError::OutputLimit`，不会交还部分结果。读取多个条目时由应用累计控制总量。

## 内存 ZIP

- `ZipWriter::new()?` 创建写入器。使用 `add(name, &data, level)?` 添加文件，`add_directory(name)?` 添加目录。目录名可省略末尾的斜杠。空文件和空归档均有效。
- 写入名称必须是以 `/` 分隔的非空 UTF-8 相对路径，最多 65535 字节。拒绝重复名称、空分段、`.`、`..`、反斜杠、冒号和内嵌零字节。原生写入失败后应丢弃该写入器。
- `finish()?` 消费写入器并返回完整的 `Vec<u8>`。未完成的写入器离开作用域时自动释放原生状态。
- `ZipReader::open(&archive)?` 借用归档。读取器存活期间请保持输入不变。读写器都支持 `len()` 和 `is_empty()`。
- `entry(i)?` 按从零开始的索引读取 `ZipEntry`。可查看 `index`、`name`、`size`、`compressed_size`、`crc32`、`method`、`is_directory`、`is_supported` 和 `is_encrypted`。无法表示成 UTF-8 的名称返回 `InvalidName`。
- `find(name)?` 按区分大小写的完整名称查找首个匹配项。用 `extract(i, limit)?` 或 `read(name, limit)?` 读取并校验 CRC-32。目录返回 `Directory`，查无此项返回 `NotFound`，CRC 不符返回 `ChecksumMismatch`。支持存储和 DEFLATE，不支持加密或分卷。
- 读取器只返回内存中的数据。外部归档的条目名可能包含绝对路径或上级目录，应用写入文件系统前需检查最终路径。

[验收用例](../../tests/stdlib_miniz.vyx) 包含独立 zlib 和 ZIP 实现生成的输入。传入额外参数运行测试程序时，依次输出三行十六进制编码的 zlib、裸 DEFLATE 和 ZIP 数据，方便独立读取器复核。
