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

## Tell a subagent more

A subagent keeps what it did and read, also after it has ended and after you restart Wright. Say *“ask the subagent that read the routes to look at the tests too”*, or tell it yourself: open its card in the web console with **Open in side panel** and type at the bottom. There you see the whole conversation with it: who asked what, what it did, and what it answered. In a terminal use `/tasks tell 1 also check the tests` while it runs.

One that is running reads your message after its current step. One that has ended goes on in the background, and Wright hears the new answer and what you asked for. Wright keeps the work of the last 32 subagents of a session.

## Let several change files at once

Subagents normally work in the same folder as Wright. When several of them change files at the same time, ask Wright to give each its own directory. Each then gets a copy of the project as it is at that moment, uncommitted changes included, as a [Git worktree](worktrees.md) on a branch of its own. The files you name in `.worktreeinclude` and your setup command apply there too.

Their changes reach your project only when they are merged. Wright does that, or you click **Merge** in the subagent's details. Changes in different places of one file are combined. Where both sides changed the same lines, nothing is lost: the button changes nothing and names the files, and Wright marks both versions in the file and resolves them. Nothing is committed.

An empty worktree is removed when the subagent ends, and a merged one after the merge. If you delete the session before merging, the work stays on its branch, `wright/<session>-<subagent>`.

## What it may do

A definition can only take tools away. It never gives a subagent more than the session has, and [approvals and shell isolation](permissions.md) work as they do without it. A defined subagent cannot start other subagents, ask you questions or use memory.

- An agent with `shell` searches with commands, so `glob` and `grep` are left out of its tools except on Windows. List them for one that has no `shell`.
- Common tools are `read`, `glob`, `grep`, `edit`, `write`, `notebook_edit`, `shell` and `web_fetch`. A tool from an [MCP server](mcp.md) is named `mcp__<server>__<tool>`, and `knowledge_search` works when document search is on.
- `shell` can change files. For a subagent that only reads, leave out `edit`, `write`, `notebook_edit` and `shell`.
- Definitions in a repository come from its authors, like its skills and `AGENTS.md`. Read them before you work in a project you do not trust.

## When it does not start

Wright does not start a subagent whose file has a mistake, names a tool the session does not have, or asks for a model it cannot reach. It tells you the reason instead of starting one with more tools. Run `wright --doctor` to check the files. It does not check tool names, because those depend on the session.
