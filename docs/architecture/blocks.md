# 能力积木

Agent 由积木组成：一块积木是一组工具，加上配套的提示词和后台工作。拆掉一块，这三样都不再出现。
用法见[用户指南](../zh-CN/blocks.md)。

## 边界

- 积木的定义、几个预设和存储格式在 `domain/model/blocks.py`。**新增工具时要归到一块**；没有归属的工具始终存在，现在只有查找工具用的 `tool_search`、`call_tool` 和运行内部的 `submit_result`，以及缺积木时才有的 `suggest_blocks`，`tests/test_blocks.py` 会检查。
- 权限、沙箱和出口检查不是积木。拆掉记忆后，出口检查仍在。
- 记忆和知识库另有自己的开关（`memory.enabled`、`knowledge.enabled`），两者都开才算装上。在底板上装时，`BlockSettings.choose` 会打开开关；预设不会打开默认关闭的知识库。
- 读文件（`read`）、改文件（`edit`）、运行命令（`shell`）也是积木，拆光后只剩规则。系统提示里和它们有关的话（编程助手的身份、提交和推送、`路径:行号`、装了哪些程序、在哪个分支）跟着工具走。
- 项目说明（`project`）没有工具，只有系统提示里的一段：用户自己的说明加上项目的 `AGENTS.md`。`render_system_prompt` 按 `PreparedTools.project` 决定带不带，压缩后重新渲染也一样。子 Agent 跟随启动它的 Agent，装进去的预设和定时任务里的预设用自己的积木（`Session.project_instructions`）。自动审查另外读取这些文件来判断授权，不受这块影响。
- 有的工具离不开另一块：没有 `shell` 就没有后台命令，没有 `edit` 就没有 `notebook_edit`（`working`、`tools_of`）。网页上后台命令和运行命令同进同出。
- 所有 MCP 服务器是一块，Skills 也是；预设可以只要其中几个，见[带哪些 MCP 服务器和 Skill](works.md#带哪些-mcp-服务器和-skill)。单个工具的开关（`tools.disabled`）只在设置的“工具”页，对所有预设生效。插件带来的东西分别属于 Skills 和 MCP，没有单独的积木。

## 组装

`composition/session_tools.py` 的 `SessionTools` 保存完整的工具列表，按积木和 MCP 的变化给出实际列表。

- 积木只在新回合开始时更换，回合中途不变；MCP 工具的变化不受这个限制。新装的工具和说明接在对话末尾，开头不变，见[工具中途增减](native-tool-calling.md#工具中途增减)。
- 会话自己的选择存在 `Session.blocks`；`None` 表示跟随打开会话时的设置。
- Plan 模式总会带上 `plan`。
- 没有 `background` 时，`shell` 换成只说前台命令的版本，调度器也拒绝后台运行。
- 子 Agent 和定时任务从同一份过滤后的列表开始。
- 服务商能加载搜到的工具时，延迟工具只在提示词里占一个名字，见[官方加载](native-tool-calling.md#延迟工具官方加载)。
- `tool_search` 和 `call_tool` 随第一块有延迟工具的积木出现。没选图片模型时，图片工具不会单独把它们带进来。

## 指出缺哪块

用户要做的事缺能力时，模型用 `suggest_blocks`（`infrastructure/tools/block_tools.py`）指出是哪几块。它只负责说，不会自己装上；装不装由用户点。

- 只有主 Agent 有，而且只在缺的积木里有值得说的时候才有：“全部”不为它付 token。子 Agent、定时任务和一次性运行没有人可以点，所以没有。只读和计划模式下也没有。
- 参数只能选缺的、现在就能用的积木。还要先设置的（没选图片模型、没有 MCP 服务器）和只是让事情更顺手的（计划、子 Agent、更多文件工具）不列，免得乱推荐。
- 网页的卡片只在它之后还没有新消息时能点，回合结束前也不能点：积木从下一回合才生效。点了以后装上，再发一条“已装上…请继续”。会话已经关闭时先打开它。
- 正式会话默认只改这个会话（`Session.blocks`），也可以存进预设；工作台的试用存进预设。

## 计算占用

`composition/block_costs.py` 用真正的提示词渲染和工具 schema 估算：一块的提示词占用，等于有它和没有它的差。读文件、改文件、运行命令共用不少规则，所以按顺序算各自多出来的部分。各块加起来与实际请求相差不超过 5%，由测试保证。
设置页没有会话，`composition/blocks.py` 用同一套工具和渲染来算；MCP 工具的占用要等本进程开过会话才知道。

`suggest_blocks` 单独算作 `offer`，缺的积木都装上后就不算。

## 设置

读文件、改文件、运行命令、项目说明比其他积木晚出现，以前存下的组合没有写它们，但是需要它们。所以文件和 `/blocks` 里的组合默认带着这四块（`IMPLIED`），除非写了 `bare`（`from_stored`、`stored`）；会话存盘时也这样写。预设文件和接口里的列表写什么就是什么，不补。

`tools.blocks` 允许项目文件设置：它只能增减工具，不能放宽权限，也不能打开记忆或知识库自己的开关。`tools.block_sets` 是以前自己起名的组合，打开网页时转成预设并清掉（`WorkSettings.adopt_block_sets`）；环境变量给的清不掉，所以不转。
