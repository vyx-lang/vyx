# DCI SDK — 架构与扩展指南

[工具用法](README.zh-CN.md) · [契约与消费边界](../../DCI.md) · [注册表](dci_plugin.py) · [插件示例](plugins/example_hello.py)

内建命令、语言 Adapter 和 Stub 编译后端与第三方插件共用一个注册表。下文的命令从仓库根目录执行。安装后使用 `vyx-dci`，直接运行源码用 `python tools/dci/dci.py`。

```
tools/dci/
├── dci.py              统一 CLI（薄壳）：组合注册表 → argparse → 分发
├── dci_plugin.py       SDK 核心：参数模型 + 三个注册表 + 插件发现
├── sdk_parameters.py   统一参数词汇表：一个概念一个 dest、规范名 + 语言别名
├── sdk_adapters.py     内建语言适配器插件（cpp / rust / zig）
├── sdk_commands.py     内建命令插件（validate / inspect / encode / decode /
│                       doctor / plugins）
├── plugins/            本地插件目录：放入即生效，无需改任何核心代码
├── stub_backend.py     Stub 后端（external 参考实现；编译策略走注册表）
├── dcib.py             DCIB 规范编解码（稳定格式层）
├── dci_validate.py     独立校验器
├── dci_adapter_msvc.py / dci_adapter_rust.py / dci_adapter_zig.py
│                       适配器实现本体（也保持可独立调用）
├── active_*.py         Active Adapter 控制面（开放泛型 semantic_id 物化）
├── rust_cargo.py       Cargo 实际 rustc 参数与环境捕获、复放
├── artifact_bundle.py  事实与实现制品校验、内容身份、原子发布
├── dci_close_instances.py 消费方实例需求的补充契约闭合
├── merge_instance_layouts.py / verify_instance_layouts.py
└── pyproject.toml      可安装为 vyx-dci-sdk（console script: vyx-dci）
```

## 稳定面（兼容性契约）

改动以下任何一项都属于破坏性变更，需要升 SDK 版本号：

* `python tools/dci/dci.py <cmd> ...` 的 CLI 表面（含别名 `adapt`/`check`/`info`、
  `--` 透传、`--target` 兼容别名，以及**全部历史参数拼写**：`--cxx`/`--rustc`/
  `--zig`/`--clang`/`--crate-name`/`--rustc-arg`/`--zig-arg`/`-I`/`-j` …）。
  统一参数只是加规范名，历史拼写一律保留为别名（见 README「One parameter set」）。
* 保留可独立调用的 [C++ Adapter](dci_adapter_msvc.py)、[实例布局合并](merge_instance_layouts.py)和[验证工具](verify_instance_layouts.py)。
* `.dcib` 二进制格式与 schema（`dcib.py` / `schema/dci-1.0.schema.json`）。
* 测试导入路径 `from tools.dci import X`。

## 扩展点 1：新增一个 CLI 子命令（最常见）

在 `tools/dci/plugins/` 放一个模块（`_` 开头的文件被跳过），导入时注册即可：

```python
# tools/dci/plugins/sign_contracts.py
import argparse
try:
    from dci_plugin import CommandPlugin, register_command
except ImportError:
    from tools.dci.dci_plugin import CommandPlugin, register_command

def _run(args):
    for c in args.contracts:
        print(f"sign {c}")
    return 0

register_command(CommandPlugin(
    name="sign",
    help="example: sign contracts",
    add_arguments=lambda sub: sub.add_argument("contracts", nargs="+"),
    handler=_run,
))
```

重新启动 CLI 后，`vyx-dci sign a.dcib` 会打印文件名。用 `vyx-dci -h` 和 `vyx-dci plugins` 查看注册信息。坏插件只会在
stderr 上告警并被跳过。该行为仅隔离插件发现错误：选择不存在的 Adapter/backend
仍须失败，不能因此消费未验证契约、猜测布局或省略所需的实现制品。

## 扩展点 2：新增一门语言适配器

实现三个钩子并注册 `AdapterPlugin`（参考 `sdk_adapters.py` 里的 rust 实现）。
**所有钩子只收一个参数**：一个 `AdapterRequest`：

```python
from dci_plugin import AdapterPlugin, AdapterRequest, register_adapter
from sdk_parameters import OptionSpec, param

def build_argv(request: AdapterRequest) -> list[str]:
    # request.sources / .output / .target / .debug_json / .stub_out / .artifacts
    # request.compiler / .compiler_args / .namespace —— 统一名，与你选用的拼写无关
    return [str(request.sources[0]), "--output", str(request.output),
            "--swiftc", request.compiler or "swiftc"]

def run(request: AdapterRequest) -> int:
    # request.argv 已经由 build_argv 填好，这里通常转调你的适配器模块 main
    return swift_adapter.main(list(request.argv))

def doctor(request: AdapterRequest) -> int:
    print(f"Swift frontend: {request.compiler or '(discovered)'}")
    return 0

register_adapter(AdapterPlugin(
    language="swift",                       # 即 --language swift
    parameters=(
        param("compiler", "--swiftc"),      # 统一名 + 本语言别名
        OptionSpec(dest="sdk_path", flags=("--sdk-path",), metavar="DIR",
                   help="Swift SDK used for the measurement"),
    ),
    build_argv=build_argv,
    run=run,
    doctor=doctor,
    max_sources=1, input_noun="crate-root .swift",
    # validate=lambda request: "..."  # 声明表达不了的规则才用它
))
```

注册后自动获得：

* `vyx-dci adapter --language swift ...` 分发，**参数表由你的声明组装**——`-h`、
  用法行、`vyx-dci doctor` 都跟着变，核心代码一行不动；
* 跨语言诊断：只有你声明的拼写在别的 `--language` 下会被拒绝（`--swiftc
  (--language swift)`），`--compiler` / `--namespace` 这类统一名自动共用；
* 输入规则（`max_sources` / `input_noun`）与 `vyx-dci plugins` 列表。

统一参数名在 `sdk_parameters.py` 的 `UNIFIED` 里，一个概念一行；用
`param("<dest>", *别名)` 声明支持它。语言私有参数直接写 `OptionSpec`。

适配器实现本体建议仍是一个可独立调用的模块（沿用 `dci_adapter_<lang>.py`
惯例），SDK 只负责分发。

### 项目集成与验收

适配器应复放生产端实际构建环境，并保持公共协议与普通库名无关。
当前 Rust Cargo 路径在 `rust_cargo.py` 捕获选定 package 的真实 rustc 调用及环境，
包含依赖、features/cfg、proc macros、build scripts 与 `OUT_DIR`，供布局和 ABI 探针复用。
统一 CLI 使用 `OptionSpec` 和 `AdapterRequest`，Rust 插件通过 `source_option="manifest_path"`
接收无位置参数的 Cargo 项目。对 `MaybeUninit` 输出，按 Cargo 包 ID 遍历目标的普通依赖，
核对实际产物并复用各库的 rustc 调用。用 `tests/dci_rust_outputs.py` 验收跨包写入、
依赖别名、同名库和并发回滚。

扩展验收应包含：

- 生产端原始 public API 与真实依赖图；不为夹具库名添加 Consumer 分支。
- 可验证的表示、ownership/lifecycle、失败模型与目标 ABI；证据不足时拒绝。
- 契约及其实现制品、依赖和 provenance 一起更新；生成 bridge 明确计入制品。
- 以 `--emit=dci-requests` 提交消费方实际使用的实例，由生产端检查约束。检查布局不匹配和约束失败的诊断。
- 对照独立编译的原生实现，检查 AOT 的 O0 与 O2、缓存失效、符号身份和错误清理。

使用[项目 Cargo 测试](../../tests/project_cargo.py)、[跨 crate 输出](../../tests/dci_rust_outputs.py)、[C++ 成员所有权](../../tests/dci_member_ownership.py)和[开放泛型](../../tests/dci_open_functions.py)作为可复现的集成范例。完整列表见[验收入口](../../DCI.md#7-排错与回归)。

> **1.1.0 破坏性变更**：`AdapterPlugin` 的钩子签名由
> `build_argv(args, headers, output, debug_json, target)` / `reject(args)` 改为
> 统一的 `build_argv(request)` / `run(request)` / `doctor(request)` 加声明式
> `parameters`。第三方适配器迁移：删掉 `reject`（把规则写成参数声明），
> 把 `args.xxx` 换成 `request.xxx`。

## 扩展点 3：新增 Stub 编译后端

[stub_backend.py](stub_backend.py) 的 `compile` 分发走注册表。以下为注册示意，实际编译回调应读取 `args` 中的源文件、输出路径和编译参数并返回退出码。

```python
from dci_plugin import StubBackendPlugin, register_stub_backend

register_stub_backend(StubBackendPlugin(
    name="my-cc",
    compile=compile_source,  # 由插件实现 compile_source(args) -> int
    languages=("cpp",),
))
```

## 可编辑安装与插件分发

在仓库根目录执行以下命令。可编辑安装会让 `vyx-dci` 直接读取当前工作树中的 Python 源码。修改入口点或依赖后要重新安装。

```bash
python -m pip install -e "./tools/dci[validate]"
vyx-dci doctor
vyx-dci plugins --json
```

安装形态下，第三方包用 importlib entry points 接入（无需碰 plugins/ 目录）：

```toml
# 你的包的 pyproject.toml
[project.entry-points."vyx_dci.commands"]
sign = "my_pkg.dci:sign_command"

[project.entry-points."vyx_dci.adapters"]
swift = "my_pkg.dci:swift_adapter"
```

## 自省

* `vyx-dci plugins` — 当前注册的适配器 / 命令 / 后端 + 来源（builtin / plugins /
  entry-point）。
* `vyx-dci plugins --json` — 机器可读快照：`adapters[*].parameters` 是各语言声明的
  拼写，`parameters` 是**合并后的参数表**（每个 dest 的全部拼写、拥有它的语言、
  取值形态）。构建工具可据此生成补全脚本 —— 补全表与 CLI 不会各说各话。

## 版本

SDK 版本定义在 `dci_plugin.py` 的 `SDK_VERSION`（`vyx-dci --version` 输出），
`pyproject.toml` 的 `version` 需与其保持同步。契约格式版本独立演化
（`CONTRACT_FORMAT` / schema），两者互不捆绑。
