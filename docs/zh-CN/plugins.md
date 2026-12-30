# 插件

[English](../plugins.md)

插件是一个文件夹，里面可以带技能、子 Agent、MCP 服务器、语言服务器和钩子，一次装好。Wright 采用 Claude Code 插件的目录结构，也认识 Codex 插件的，所以很多现成的插件可以直接用。

## 查找插件

在网页控制台里打开 **设置 › 插件 › 发现**。首页是精选和热门插件，[MCP 服务器](mcp.md)也在这里，一次搜索两样都能找到。也可以只看带 Skill、钩子等某一类内容的，点一下就能安装。点卡片，能看到它包含什么、会运行什么、哪些部分在 Wright 里不能用，还可以打开它的源代码。

右上角可以选择用哪些市场。默认只开 Claude 官方，另外列出了 Claude 社区、Anthropic 办公、Codex 官方、Trail of Bits 和 Superpowers。社区市场由任何人投稿，安装前先看清内容。

在终端里：

```bash
wright plugin search review
```

```bash
wright plugin install code-review@claude-plugins-official
```

只有一个市场有这个插件时，写名称就够了。市场是带有 `.claude-plugin/marketplace.json` 或 `.agents/plugins/marketplace.json`（Codex）的仓库或文件夹。点 **添加其他市场** 可以添加别的，或者：

```bash
wright plugin marketplace add OWNER/REPO
```

`marketplace list`、`marketplace update`、`marketplace remove` 用来管理市场。列表超过一天，Wright 会重新下载。移除市场后，从它安装的插件会保留。

## 从地址安装

```bash
wright plugin install anthropics/claude-code commit-commands
```

来源可以是 GitHub 上的 `OWNER/REPO`、Git 仓库地址，或本机的一个文件夹。仓库里有多个插件时，在后面加上要装的名称；不加的话，Wright 会列出所有名称。`--ref` 用来指定分支、标签或完整的提交号。

Wright 会显示插件包含什么。如果带有钩子或 MCP 服务器，会先列出这些程序和地址并询问，因为它们在沙箱外运行。脚本里用 `--yes` 表示同意。只安装你信任的插件：它的技能和子 Agent 同样会指挥模型做事。

安装后，新会话就会使用：

- **技能和命令**的名称是 `/插件:技能`，例如 `/commit-commands:commit`。合适的时候 Wright 也会自己使用。
- **子 Agent** 的名称是 `插件:Agent`，可以点名要求使用。
- **MCP 服务器**的名称是 `插件-服务器`。你自己的 `mcp.json` 里有同名服务器时，以你的为准。见 [MCP 服务器](mcp.md)。
- **钩子**在每个会话里运行，和你自己的钩子文件一起生效。钩子给你的话显示为提示，给模型的话会加进对话。

- **语言服务器**会报告修改引入的错误、查找符号，支持的语言比 Wright [自带的](configuration.md#语言服务器检查修改查找符号)更多。它们在沙箱里运行，所以安装时不会询问。需要的程序要自己装，例如 PHP 要装 `intelephense`：

```bash
wright plugin install anthropics/claude-plugins-official php-lsp
```

## 管理

在网页控制台里打开 **设置 › 插件**，可以安装、更新、开关和移除插件。在终端里用命令：

```bash
wright plugin list
```

```bash
wright plugin update
```

`update` 可以加一个名称，不加就更新全部。新版本要运行别的程序时会再次询问。`disable 名称` 和 `enable 名称` 用来停用和启用，`remove 名称` 用来删除。`wright --doctor` 会指出已安装插件里用不了的部分。

插件保存在 `~/.wright/plugins`。Agent 可以读取里面的文件，也可以按平常的权限运行脚本，但永远不能修改。

## 自己写一个

```text
my-plugin/
  .claude-plugin/plugin.json    {"name": "my-plugin", "version": "0.1.0", "description": "..."}
  skills/review/SKILL.md        一个技能，见 skills.md
  commands/ship.md              只有一个文件的技能
  agents/tester.md              一个子 Agent，见 subagents.md
  .mcp.json                     格式和 mcp.json 相同
  .lsp.json                     语言服务器，Claude Code 的格式
  hooks/hooks.json              Claude Code 的格式，或 Wright 钩子文件的格式
```

除了 `plugin.json`，其余都可以不写。也可以用 `.wright-plugin/plugin.json`，两个都有时以它为准；Codex 的 `.codex-plugin/plugin.json` 最后才看。在技能、MCP 服务器、语言服务器和钩子里，`${CLAUDE_PLUGIN_ROOT}` 表示插件所在的文件夹，`${CLAUDE_PLUGIN_DATA}` 表示更新后仍会保留的数据文件夹；把前缀换成 `WRIGHT_` 也可以。

用 `wright plugin install ./my-plugin` 安装自己的文件夹。它会在原处使用，所以改动对每个新会话立即生效。

## 和 Claude Code 的区别

- 为 Claude Code 写的钩子支持这些事件：`SessionStart`、`UserPromptSubmit`、`PreToolUse`、`PostToolUse`、`PostToolUseFailure`、`Stop`、`SubagentStart`、`SubagentStop`、`PreCompact` 和 `PostCompact`。它们看到的是自己认识的工具名，例如 `Bash` 和 `Edit`；推送和创建 PR 会显示成 `git push` 和 `gh pr create` 命令。
- 其他事件的钩子，以及提示词、Agent、HTTP 请求、MCP 工具类型的钩子不会运行，`wright plugin list` 和**设置 › 插件**会列出来。`PreCompact` 钩子不能阻止压缩。
- 钩子回答“允许”只会在会话范围内省去一次询问，不能越过你自己的规则、沙箱的联网限制和推送前的确认。
- 在 Windows 上，装了 Git for Windows 时用 Git Bash 运行钩子，否则用 PowerShell。
- 子 Agent 里 `sonnet` 之类的 `model` 会被忽略，使用和其他子 Agent 相同的模型。用 `disallowedTools` 限制自己的子 Agent 不能使用。
- 语言服务器用来检查修改和查找符号，不能联网，也不能改动项目。需要 `user_config` 的不能使用；macOS 上的 `sourcekit-lsp`（Swift）也不能使用。Windows 上暂时都不能用。
- 输出风格和状态栏会被忽略，Codex 插件里的 ChatGPT 连接器（`apps`）也是。
