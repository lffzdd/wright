# 自定义子 Agent

[用户指南](README.md) · [English](../subagents.md)

Wright 可以把任务的一部分交给子 Agent。子 Agent 在独立的上下文里工作，完成后汇报结果。如果你每次都要用同一种角色，或者想要一个工具更少的子 Agent，可以自己定义。

## 定义一个子 Agent

在项目中创建 `.wright/agents/bug-hunter.md`，写入以下内容。

```markdown
---
name: bug-hunter
description: 找出会让函数崩溃的输入。发布前使用。
tools: [read, grep, glob, ls]
model: openai/gpt-6-luna
---

阅读指定的代码，找出会让它崩溃的输入。
每个问题都注明文件、行号，并给一个简短的例子。
```

| 字段 | 含义 |
|---|---|
| `name` | 必填，和文件名一致：小写字母、数字和连字符 |
| `description` | 必填，Wright 根据它判断什么时候使用 |
| `tools` | 可选，它只能用这里列出的工具。不写这一行，就能用子 Agent 可用的全部工具；写 `[]` 表示不给任何工具 |
| `model` | 可选，[模型列表](models.md)中的 `厂商/模型`。不写则使用子 Agent 平时用的模型 |

字段下方的正文是子 Agent 的工作说明。想在所有项目中使用，就把文件放到 `~/.wright/agents/`。同名时项目中的文件优先。

新建会话，发送「用 bug-hunter 检查 src/parser.py」。描述合适时，Wright 也会自己选用它。

项目 `.claude/agents` 里的子 Agent 也能直接用。其中的工具会对应到 Wright 的工具，`sonnet` 这类模型名会换成子 Agent 平时用的模型。同名时以 `.wright/agents` 里的文件为准。

## 给子 Agent 追加要求

子 Agent 做过、读过的内容会保留，结束后和重启 Wright 后都在。可以对 Wright 说“让刚才读路由的子 Agent 再看看测试”，也可以自己告诉它：在网页的子 Agent 卡片上点 **在侧边栏打开**，在底部输入。那里能看到和它的整段对话：每一轮是谁交代的、它做了什么、答了什么。终端里可以在它运行时用 `/tasks tell 1 顺便看看测试`。

正在运行的子 Agent 做完当前这一步就会看到。已经结束的会在后台接着做，Wright 会得知新的回答和你追加的要求。每个会话保留最近 32 个子 Agent 的工作内容。

## 让几个子 Agent 同时改代码

子 Agent 平时和 Wright 在同一个目录工作。需要几个同时改文件时，让 Wright 给每个子 Agent 一个独立目录。每个子 Agent 拿到项目当时的一份副本，没提交的改动也在内，它是一个 [Git worktree](worktrees.md)，有自己的分支。`.worktreeinclude` 里的文件和准备命令在这里同样生效。

它们的改动合并后才会进入你的项目。可以由 Wright 合并，也可以在子 Agent 详情里点 **合并**。同一个文件里不同位置的改动会合在一起。两边改了同样的几行时不会丢内容：点按钮不会改动任何文件，只列出有冲突的文件；由 Wright 合并时，它在文件里标出两个版本并解决。合并不会提交。

没有改动的目录在子 Agent 结束时删除，合并过的在合并后删除。没合并就删除会话时，改动留在分支 `wright/<会话>-<子 Agent>` 上。

## 它能做什么

定义文件只能减少工具，不会让子 Agent 拥有会话没有的工具。[审批和 Shell 隔离](permissions.md)照常生效。自定义的子 Agent 不能再启动其他子 Agent，不能向你提问，也不能使用记忆。

- 有 `shell` 的 Agent 用命令搜索，除了在 Windows 上，不再带 `glob` 和 `grep`。没有 `shell` 的才需要写上它们。
- 常用工具有 `read`、`glob`、`grep`、`edit`、`write`、`notebook_edit`、`shell` 和 `web_fetch`。[MCP 服务器](mcp.md)的工具写作 `mcp__<服务器>__<工具>`；开启文档检索后还可以用 `knowledge_search`。
- `shell` 也能修改文件。想要只读的子 Agent，就不要写 `edit`、`write`、`notebook_edit` 和 `shell`。
- 仓库里的定义和仓库里的技能、`AGENTS.md` 一样，由仓库作者编写。在不信任的项目中工作前，请先看一遍。

## 没有启动时

如果文件有错误、列出了会话中没有的工具，或指定的模型无法使用，Wright 不会启动这个子 Agent，也不会换成一个工具更多的，而是告诉你原因。可以运行 `wright --doctor` 检查这些文件。它不检查工具名，因为可用工具取决于具体会话。
