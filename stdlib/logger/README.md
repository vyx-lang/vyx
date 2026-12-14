# std:logger

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_logger.vyx)

[准备脚本](build/prepare.vyx)在构建期提取目标契约。[Vyx 导入声明](native/bindings.vyx)随包发布，编译时由 Vyxc 核对。

在项目中声明一次依赖，执行 `vyxc build` 即可构建。

```toml
[project]
name = "hello"
default = "app"

[dependencies]
logs = "std:logger"

[targets.app]
sources = ["main.vyx"]
deps = ["logs"]
```

```vyx
module hello;
use std.logger;

fn main() -> i32 {
    set_level(Level::Info);
    flush_on(Level::Warn);
    info("服务就绪");
    if (enabled(Level::Debug)) {
        debug("调试信息");
    }
    return 0;
}
```

`trace`、`debug`、`info`、`warn`、`error`、`critical` 和 `log(Level, &str)` 使用 spdlog 默认的同步日志器。`level()` 读取阈值，`set_level(Level::Off)` 关闭输出，`flush_on` 设置立即刷新的最低级别。配置作用于进程内的 spdlog 注册表。消息按长度借用，允许子串、花括号、百分号和内嵌零字节。需要插值时使用 Vyx 字符串插值。

## 构建过程

1. Vyx 的 `pre-build` 脚本在当前项目的构建目录内准备 [spdlog v1.15.3](https://github.com/gabime/spdlog/releases/tag/v1.15.3)。首次构建下载源码包并校验固定的 SHA-256，然后用 CMake、Ninja 与 Clang 构建关闭异常的静态库。
2. 现有 DCI C++ Adapter 从上游公共头扫描 `spdlog::*` 的标量函数，并让 Clang 根据枚举与字符串视图实参选择日志模板。Adapter 生成的 `instances.cpp` 只包含头文件与选中模板的显式实例化。生产端核验定义、链接符号与异常边界，写入 `spdlog.dcib`。
3. 构建脚本将随包发布的 [std.logger.native 声明](native/bindings.vyx) 原样放到契约旁边，无需运行 Converter。Vyxc 按契约中的函数名解析目标平台的链接符号，复核 ABI、借用方向、字段顺序、对齐和析构责任。最终程序直接链接 spdlog 与模板实例。部署可执行文件时不需要契约、DCI 工具或 Python。

使用目标为本机的构建。Windows x86-64 MSVC 和 Linux x86-64 已验收。交叉构建会提前报错。将 `VYX_SPDLOG_ARCHIVE` 设为本地 v1.15.3 的 GitHub 源码 tar.gz 绝对路径可离线构建，校验规则不变。多次构建复用 `$VYX_BUILD_DIR/std.logger/` 下的产物。

可直接查阅 [logger.vyx](logger.vyx) 的公开接口和 [native/bindings.vyx](native/bindings.vyx) 的完整导入签名。修改绑定只会更新构建目录中的声明并重新编译受影响的 Vyx 代码。升级 spdlog 时需对照新契约核对声明，签名或视图布局不兼容时编译会失败。

构建机需要 Clang++ 和配套 C++ 标准库。独立 DCI 工具使用 Python 3.10 或更高版本和 `jsonschema>=4.18`，Python 3.10 还需 `tomli`。可用 `VYX_PYTHON` 选择解释器，用 `VYX_DCI_TOOL` 指向外置 SDK 的 `dci.py`。仓库和发布包默认从 `tools/dci` 查找。

用 `VYX_LOGGER_TESTS=1` 或指定 `VYX_SPDLOG_ARCHIVE` 运行 CTest 的 `build.logger`，验证依赖生成、增量构建、原生符号、错误契约拒绝和独立运行。
