# Wright

[![CI](https://github.com/lffzdd/wright/actions/workflows/ci.yml/badge.svg)](https://github.com/lffzdd/wright/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

English · [简体中文](README.zh-CN.md)

**An open-source coding agent that remembers your project and shows its work.**

Write code in your terminal or the local Web console. Wright carries project conventions across sessions. You can inspect the instructions, memories and tool results behind each reply.

[Quick start](#quick-start) · [Memory](#long-term-memory) · [Demos](#wright-in-action) · [Privacy and permissions](#privacy-and-permissions) · [User guide](docs/README.md)

![Wright uses Decimal in a new session and asks before pushing a remembered email address](docs/assets/tour-memory.gif)

<sub>Wright remembers to use <code>Decimal</code> for money. When a push would send a saved email address, it pauses for approval. <a href="docs/assets/tour-memory.mp4">Watch the full demo (71s)</a></sub>

> Wright is in early development. Expect breaking changes.

## Why Wright

- **Reuse past fixes.** When one approach fails and another works, Wright can learn from the difference.
- **Choose what Wright remembers.** Trace a saved rule back to its source, correct it or ask Wright to forget it.
- **Check a reply.** Follow each model call from the prompt to the tool results and see how many tokens it used.
- **Choose your model.** Use OpenAI, Anthropic, Google, DeepSeek, Zhipu, Qwen or a [compatible endpoint](docs/models.md).
- **Work in parallel.** Give each Web session its own Git worktree and review changes before committing.

## Quick start

Requires Git, Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
uv tool install git+https://github.com/lffzdd/wright
```

To update later, run `wright update`. See [Getting started](docs/getting-started.md#update-or-remove-wright) to go back or remove it.

Coming from Claude Code or Codex? `wright import` [takes over your settings and recent conversations](docs/import.md).

Run `wright` from your project directory. In the Web console, open **Settings → Models**, add an API key and choose a model, or [sign in with ChatGPT](docs/models.md). To stay in the terminal, follow [these steps](docs/getting-started.md#work-only-in-the-terminal).

In a new session, ask Wright to find the test command.

> How do I run the tests in this project? Cite the files you used. Don’t change anything.

Open **View model requests** under the reply to check which files the model saw. Then [try a project rule in a new session](docs/memory.md).

| Command | Interface |
|---|---|
| `wright` | Web console on `127.0.0.1` |
| `wright "…"` | Web console, starting with this task |
| [Desktop app](docs/desktop.md) | The web console in a window of its own |
| `wright --ui tui` | Terminal UI |
| `wright --ui cli` | Plain REPL |
| `wright -p "…"` | [One task](docs/scripting.md), then exit. Also as a [GitHub Action](docs/github-action.md) |
| `wright --ui acp` | [Inside an editor](docs/editors.md) such as Zed |
| `wright --bg "TASK"` | A task that [goes on without a terminal](docs/background.md) |
| `wright remote pair` | [Your phone](docs/phone.md), through a relay of your own |
| `wright --ui headless` | [Scheduled tasks](docs/schedules.md) without a UI |

## Long-term memory

Ask a new session *“How did we get the tests to pass last time?”* and Wright can look up what it tried. It remembers two kinds of things.

![Four things: what to follow, what is good to know, what is under way, and what was done.](docs/assets/memory/types.svg)

Each memory belongs to a space. Episodes stay with the project where the work happened.

![Three spaces: global, project and personal topic. All hold what to follow, references and what is under way. Projects and topics also hold episodes.](docs/assets/memory/spaces.svg)

Each fact shows whether you said it or Wright inferred it. Facts taken from tool output wait for your confirmation.

[How memory works](docs/how-memory-works.md) · [Review, correct or forget a memory](docs/memory.md)

## Wright in action

**Inspect a model request.** Step back through the calls behind a bug fix and see exactly what the model received. [Watch MP4](docs/assets/tour-context.mp4)

![Stepping through the calls behind a bug fix, from the system prompt to tool results and the reply](docs/assets/tour-context.gif)

**Fix two bugs and run the tests.** This gpt-6-luna run took 22 seconds on a ChatGPT plan. [Watch MP4](docs/assets/demo.mp4)

![Wright fixing two bugs and running the tests in the Web console](docs/assets/demo.gif)

<details>
<summary>More demos · Worktrees, forks, approvals, sub-agents, schedules and TUI</summary>

<table>
  <tr>
    <td width="50%"><a href="docs/assets/tour-parallel.mp4"><img src="docs/assets/tour-parallel.png" alt="Parallel worktrees"></a></td>
    <td width="50%"><a href="docs/assets/tour-fork.mp4"><img src="docs/assets/tour-fork.png" alt="Fork a conversation or edit an earlier message"></a></td>
  </tr>
  <tr>
    <td align="center"><sub>Parallel worktrees · <a href="docs/assets/tour-parallel.mp4">MP4</a></sub></td>
    <td align="center"><sub>Fork a conversation or edit an earlier message · <a href="docs/assets/tour-fork.mp4">MP4</a></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/web-approval.png" alt="Wright asking for approval before editing a file"></td>
    <td width="50%"><img src="docs/assets/subagents.png" alt="Two subagents reviewing code in parallel"></td>
  </tr>
  <tr>
    <td align="center"><sub>Review a proposed edit</sub></td>
    <td align="center"><sub>Sub-agents working in parallel</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/schedules.png" alt="The Schedules page with a daily test run"></td>
    <td width="50%"><img src="docs/assets/tui.png" alt="The same session in the terminal UI"></td>
  </tr>
  <tr>
    <td align="center"><sub>Scheduled jobs</sub></td>
    <td align="center"><sub>The same session in the terminal UI</sub></td>
  </tr>
</table>

</details>

## Privacy and permissions

Wright stores sessions locally under `~/.wright` and keeps model requests for 14 days by default. Your provider receives the context for each call, which can include code, tool output and [recalled memories](docs/how-memory-works.md#what-can-leave-the-machine).

Shell commands run in a sandbox by default. Inside the project, edits and sandboxed commands run without asking. Network access and changes outside the project normally require [approval](docs/permissions.md).

## Documentation

[Getting started](docs/getting-started.md) · [User guide](docs/README.md) · [Configuration](docs/configuration.md) · [Troubleshooting](docs/troubleshooting.md)

[Contributing](CONTRIBUTING.md) · [Architecture](docs/architecture/README.md) · [MIT License](LICENSE)
