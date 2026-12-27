# Vyx 编辑器扩展验收示例

这是可独立打开和构建的普通 Vyx 项目，不依赖任何编辑器扩展。使用 Vyx SDK 0.4.71 或更新版本。

- 打开本目录（而非 Plugins 根目录），默认目标为 app。
- src/main.vyx 调用另一模块的 sum_to。尝试悬停、补全、转到定义、查找引用与安全重命名。
- 删除一个分号或把整数返回值改成布尔值可验证诊断；撤销更改后恢复。
- 构建与运行：vyxc build、vyxc run。正常输出 Vyx editor project: 45。
- vyxc check 检查语义、所有权及项目依赖；vyxc test 运行 math_test。
- 调试：vyxc build --debug --artifact-file debug-artifact.txt，在 math.vyx 的 result += i; 设置断点，观察 result、i、n，用真实 DAP 后端启动生成的程序。
- 退出后如需清理，删除本项目自己生成的 .vyx/ 和自选 debug-artifact.txt 即可。不要删除 SDK 或编辑器配置。
