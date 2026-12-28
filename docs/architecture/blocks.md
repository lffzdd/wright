# 能力积木

Agent 由积木组成：一块积木是一组工具，加上配套的提示词和后台工作。拆掉一块，这三样都不再出现。
用法见[用户指南](../zh-CN/blocks.md)。

## 边界

- 积木的定义、三个预设和存储格式在 `domain/model/blocks.py`。**新增工具时要归到一块**；没有归属的工具始终存在，`tests/test_blocks.py` 会检查。
- 权限、沙箱和出口检查不是积木。拆掉记忆后，出口检查仍在。
- 记忆和知识库另有自己的开关（`memory.enabled`、`knowledge.enabled`），两者都开才算装上。在底板上装时，`BlockSettings.choose` 会打开开关；预设不会打开默认关闭的知识库。
- 所有 MCP 服务器是一块。插件带来的东西分别属于 Skills 和 MCP，没有单独的积木。

## 组装

`composition/session_tools.py` 的 `SessionTools` 保存完整的工具列表，按积木和 MCP 的变化给出实际列表。

- 积木只在新回合开始时更换，回合中途不变；MCP 工具的变化不受这个限制。更换会让厂商的提示词缓存失效一次。
- 会话自己的选择存在 `Session.blocks`；`None` 表示跟随打开会话时的设置。
- Plan 模式总会带上 `plan`。
- 没有 `background` 时，`shell` 换成只说前台命令的版本，调度器也拒绝后台运行。
- 子 Agent 和定时任务从同一份过滤后的列表开始。
- `tool_search` 和 `call_tool` 随第一块有延迟工具的积木出现。没选图片模型时，图片工具不会单独把它们带进来。

## 计算占用

`composition/block_costs.py` 用真正的提示词渲染和工具 schema 估算：一块的提示词占用，等于有它和没有它的差。各块加起来与实际请求相差不超过 5%，由测试保证。
设置页没有会话，`composition/blocks.py` 用同一套工具和渲染来算；MCP 工具的占用要等本进程开过会话才知道。

## 设置

`tools.blocks` 允许项目文件设置：它只能增减工具，不能放宽权限，也不能打开记忆或知识库自己的开关。`tools.block_sets` 保存用户自己起名的组合，只能由用户设置。
