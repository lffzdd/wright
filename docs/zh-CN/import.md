# 从 Claude Code 或 Codex 导入

[用户指南](README.md) · [English](../import.md)

Wright 可以导入你的设置和近期会话。它只读取另一个工具的文件，不会改动；Wright 里已有的内容也不会被覆盖。

在项目里运行：

```bash
wright import
```

它会先列出要导入什么、哪些不导入以及原因，你同意后才开始。`--dry-run` 只看列表。只导入一个工具用 `wright import claude` 或 `wright import codex`；只导入一类用 `--only`，例如 `--only sessions`。

在 Web 控制台里，打开 **设置 → 通用 → 导入**，勾选要导入的内容。

## 会导入什么

| | 来自 Claude Code | 来自 Codex |
|---|---|---|
| 你的说明 | `~/.claude/CLAUDE.md` | `~/.codex/AGENTS.md` |
| 权限规则 | 你的设置和当前项目的设置 | `~/.codex/rules` |
| MCP 服务器 | 你的，以及你给当前项目加的 | `config.toml` |
| 钩子 | 你的设置 | `config.toml` 或 `hooks.json` |
| Skills 和命令 | `skills`、`commands` | `skills`、`prompts`、`~/.agents/skills` |
| 子 Agent | `agents` | `agents` |
| 会话 | 最近 30 天，最多 50 个 | 最近 30 天，最多 50 个 |

项目自己的 `CLAUDE.md`、`AGENTS.md`、`.mcp.json` 和 `.claude` 里的 skills 不用导入，Wright 会直接读取。

MCP 服务器的设置里可能有密钥，会随服务器一起复制过来。

## 会话

会话会放到它所属的项目里，保留原来的时间，可以接着聊。工具调用会保留，较长和较早的结果会截短，图片不导入。模型会知道这些文件后来可能变过。

如果你又在原来的工具里继续聊了，再导入一次就会更新；但在 Wright 里也用过的会话不会被覆盖。

## 不会导入什么

模型和审批模式的选择、环境变量和插件不导入。插件请用 [`wright plugin`](plugins.md) 安装。Wright 无法准确表达的规则也不导入，用到时会询问你。
