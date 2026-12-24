# Your own subagents

[User guide](README.md) · [简体中文](zh-CN/subagents.md)

Wright can hand part of a task to a subagent, which works in its own context and reports back. Define your own when you want the same role each time, or one that has fewer tools.

## Define one

Create `.wright/agents/bug-hunter.md` in the project with the following content.

```markdown
---
name: bug-hunter
description: Finds inputs that make a function crash. Use it before a release.
tools: [read, grep, glob, ls]
model: openai/gpt-6-luna
---

Read the code you are given and look for inputs that make it crash.
Report each one with the file, the line and a short example.
```

| Field | Meaning |
|---|---|
| `name` | Required. Same as the file name: lowercase letters, digits and hyphens |
| `description` | Required. Wright reads it to decide when to use the subagent |
| `tools` | Optional. The only tools it gets. Without this line it gets every tool a subagent can have; `[]` means none |
| `model` | Optional. A `provider/model` from your [model list](models.md). Without it, the model subagents normally use |

The text below the fields is the subagent's instructions. For all projects, put the file in `~/.wright/agents/` instead. A project file wins when both have the same name.

Start a new session and ask *“Use bug-hunter on src/parser.py.”* Wright can also pick it on its own when the description fits.

Wright also uses the subagents in the project's `.claude/agents`. Their tools are matched to Wright's, a model such as `sonnet` is replaced by the one subagents normally use, and a file in `.wright/agents` with the same name wins.

## What it may do

A definition can only take tools away. It never gives a subagent more than the session has, and [approvals and shell isolation](permissions.md) work as they do without it. A defined subagent cannot start other subagents, ask you questions or use memory.

- Common tools are `read`, `ls`, `glob`, `grep`, `edit`, `write`, `notebook_edit`, `shell`, `web_fetch` and `http_request`. A tool from an [MCP server](mcp.md) is named `mcp__<server>__<tool>`, and `knowledge_search` works when document search is on.
- `shell` can change files. For a subagent that only reads, leave out `edit`, `write`, `notebook_edit` and `shell`.
- Definitions in a repository come from its authors, like its skills and `AGENTS.md`. Read them before you work in a project you do not trust.

## When it does not start

Wright does not start a subagent whose file has a mistake, names a tool the session does not have, or asks for a model it cannot reach. It tells you the reason instead of starting one with more tools. Run `wright --doctor` to check the files. It does not check tool names, because those depend on the session.
