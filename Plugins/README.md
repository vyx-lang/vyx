# Vyx 编辑器插件

本目录提供三套独立的编辑器扩展，由同一个 Vyx 编译器驱动；不会在插件中复制一套伪类型系统。源码文件 `.vyx`、接口文件 `.vyi` 的语言识别和本地语法高亮属于宿主插件，语义分析和调试来自实际工具链。

- [VS Code / 兼容平台](vscode/README.md)
- [Microsoft Visual Studio IDE](visualstudio/README.md)
- [JetBrains IntelliJ Platform](jetbrains/README.md)
- [共享示例工程](examples/hello-vyx/README.md)
- [离线校验与打包收集](tools/collect_artifacts.py)

## 准备 SDK

插件不捆绑编译器、LLVM、CMake、Ninja 或调试器，也不会偷偷下载、联网执行项目或改变全局 PATH。可由插件中的 SDK 浏览/下载入口选择本地编译器，或由用户明确确认后从 [Vyx Releases](https://github.com/vyx-lang/vyx/releases/latest) 安装对应宿主原生 SDK；扩展版本为 0.4.73，当前编译器验收基线 0.4.71 / commit `90d8b15`。保留 SDK 目录结构，并按各宿主环境要求配置本机 Clang/CMake/Ninja。Debug 使用 LLDB-DAP 或具备 Python DAP 支持的 GDB。

如果未检测到可用本地 SDK，插件提供浏览、下载官方 Latest、历史版本（API 可用时）及取消，不会未经点击联网或安装。已安装 SDK 保存在宿主专用用户目录，不修改系统 PATH。详细安全契约见 [SDK 发布与验证](tools/sdk-distribution.md)。

可以将 SDK 的 `bin` 目录放进当前开发终端 PATH，或者在插件中选择实际 `vyxc` / `vyxc.exe` 入口。不同 IDE 的配置位置见各自文档。所有命令在打开的项目根目录或选定的 Vyx.toml 中执行；项目构建和调试属于真实主机操作，须使用可信工作区。

## 安装范围

| 宿主 | 扩展包 | 功能入口 |
| --- | --- | --- |
| VS Code（Node 扩展宿主） | Vyx vscode VSIX | Vyx 新建项目引导、Tasks、Run and Debug 自动配置 |
| Visual Studio 2022 17.14+ 与 2026 18.9+（Windows x64，分别包） | 原生 VSIX | 文件 → 新建项目 → 搜索 Vyx；原生 VC 项目系统通过 vyxc 构建，F5/Ctrl+F5，VS 自身 PDB 调试器 |
| JetBrains 2026.3 / 263 系列 | IntelliJ Platform ZIP | New Project → Vyx Executable / Library；Run/Debug Configurations → Vyx（CLion/IDEA 已无头验证）；特殊宿主 File → New Vyx Project…；真实平台 LSP 与可选 LSP4IJ DAP |

VS Code 兼容编辑器及 JetBrains 其他产品是否可加载，还取决于宿主扩展 API、IDE 版本、功能模块与许可证。请以各插件的实际测试矩阵为准，不能将包格式兼容等同逐一运行过全部 IDE。Visual Studio for Mac 已不是这一套 Windows VSIX 的目标。

### 本地安装和卸载

这是 0.4.73 升级包。如果已安装 0.4.71 / 0.4.72，请在相应宿主中安装同 ID 的新包并按提示 Reload Window / 重启 IDE。确认 Installed Plugins/Extensions 中显示 0.4.73 后再尝试新建项目；0.4.73 新增原生路径选择器、紧凑设置表单及用户主动选择的官方 SDK 下载管理。0.4.72 已包含原生创建项目与运行/调试配置。

1. VS Code：Extensions → Install from VSIX；也可使用 `code --install-extension <VSIX路径>`。卸载：Extensions 中找到 Vyx Language，或 `code --uninstall-extension vyx-lang.vyx-language`。不需要同时安装另一个 Visual Studio VSIX。
2. Visual Studio：关闭要安装的 IDE 实例，打开专用于 Visual Studio 的 VSIX，并在 VSIX Installer 中核对正确实例；Extensions → Manage Extensions 执行卸载。不要把 VS Code VSIX 交给这个安装器。
3. JetBrains：Settings → Plugins → 齿轮 → Install Plugin from Disk，选择原生 JetBrains ZIP；重启 IDE 后在 Installed Plugins 里可禁用或卸载。若 IDE 缺少平台 LSP 或 DAP 客户端，其可选功能需要相应宿主支持，不能靠只注册扩展冒充已启用。

## 验收工程

直接打开 [examples/hello-vyx](examples/hello-vyx) 作为项目根目录，编译器通过该清单发现项目文件。

- 在 main.vyx 对 sum_to 使用 hover、completion、definition、references 和 rename，验证跨模块真实语义；格式化使用编译器。
- 编译：`vyxc build`，检查：`vyxc check`，测试：`vyxc test`，运行：`vyxc run`。
- 调试构建：`vyxc build --debug --artifact-file debug-artifact.txt`。打开 debug-artifact.txt 得到产物路径，在 math.vyx 的 result += i 处设断点。选择真实 DAP 支持的 IDE，或 Visual Studio 自身 PDB 调试引擎。
- 自定义调试服务参数由 `vyxc dap --help` 查看，`vyxc dap --probe` 用于接口能力探测，不能单凭 probe 认定调试完整通过。

## 本地构建与产物

共享工程还可在任一宿主终端直接验收：

    python Plugins/tools/verify_fixture.py --compiler "<SDK>/bin/vyxc.exe"

验证使用隔离工作区副本、真实编译与运行结果、真实原生调试信息，并在退出前核对原始源文件哈希。Unix 宿主使用其适用的 vyxc 可执行文件。


各扩展维护独立源代码、工具链依赖和构建命令，避免 Visual Studio SDK、VS Code Node 依赖和 IntelliJ Platform SDK 彼此污染。构建完成后统一使用 `tools/collect_artifacts.py` 离线校验 VSIX / ZIP 结构与 manifest、为四份独立插件包生成 SHA-256 及 manifest.json 清单。插件包存放于忽略的 `artifacts/`。统一安装包 Vyx-Editor-Extensions-0.4.73.zip 内含四份包、各自校验文件、安装指南和共享示例，解包后按需安装对应 IDE 的实际扩展。源码仓库中不需要提交生成物或 SDK。

四套包单独构建完成后，在仓库根目录执行：

    python Plugins/tools/collect_artifacts.py --vscode Plugins/vscode/dist/vyx-language-0.4.73.vsix --visualstudio Plugins/visualstudio/artifacts/Vyx.VisualStudio-2022-0.4.73.vsix --visualstudio2026 Plugins/visualstudio/artifacts/Vyx.VisualStudio-2026-0.4.73.vsix --jetbrains Plugins/jetbrains/build/vyx-jetbrains-0.4.73.zip

本目录不包含商店发布任务，也不自动安装、启用或覆盖用户的真实 IDE 配置。插件与编译器源码版本可独立验证；SDK 更新后建议运行各插件的协议和安装回归。
