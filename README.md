# Wright

[![CI](https://github.com/lffzdd/wright/actions/workflows/ci.yml/badge.svg)](https://github.com/lffzdd/wright/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

English · [简体中文](README.zh-CN.md)

**An open-source coding agent that remembers your preferences and draws on past work.**

Wright writes code in your terminal or local Web console. Inspect the project rules and past experiences it brings into each model request.

[Quick start](#quick-start) · [Memory](#long-term-memory) · [Demos](#wright-in-action) · [Privacy and permissions](#privacy-and-permissions) · [User guide](docs/README.md)

![Wright uses Decimal in a new session and asks before writing a remembered email address to a file](docs/assets/tour-memory.gif)

<sub>In a new session, Wright uses <code>Decimal</code> for money and asks before putting a saved email address in <code>AUTHORS</code>. <a href="docs/assets/tour-memory.mp4">Watch MP4</a></sub>

> Wright is in early development. Expect breaking changes.

## Why Wright

- **Reuse past work.** Wright can extract a lesson from a failed attempt followed by a successful one.
- **Control memory.** Check where a fact came from, correct it or forget it.
- **Inspect a reply.** Step through the prompts, tools, responses and token counts behind it.
- **Choose your model.** Use OpenAI, Anthropic, Google, DeepSeek, Zhipu, Qwen or a [compatible endpoint](docs/models.md).
- **Work in parallel.** Give each Web session its own Git worktree and review changes before committing.

## Quick start

Requires Git, Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/lffzdd/wright.git
cd wright
uv tool install .
```

Run `wright` in your project. Open **Settings → Models**, add an API key and pick a model. For ChatGPT sign-in, see [Models](docs/models.md).

| Command | Interface |
|---|---|
| `wright` | Web console on `127.0.0.1` |
| `wright --ui tui` | Terminal UI |
| `wright --ui cli` | Plain REPL |
| `wright --ui headless` | [Scheduled tasks](docs/schedules.md) without a UI |

## Long-term memory

Wright keeps project conventions, past work and promises in three kinds of records.

| Type | Example |
|---|---|
| **Fact** | This project uses `uv` to manage dependencies. |
| **Episode** | Last time, `pytest` failed on a missing dependency. The tests passed with `uv run pytest`. |
| **Commitment** | Remind me to document the test setup before release. |

Facts and commitments can belong to **global, project or personal spaces**. Episodes stay with the project where the work happened.

> *Figure placeholder · Three memory types across three spaces*

If tests fail again, Wright can recall the earlier attempt and check the current configuration before retrying that command. You can see which facts you supplied, which Wright inferred and which came from tools. Unconfirmed external facts stay out of recall.

[How memory works](docs/how-memory-works.md) · [Review, correct or forget a memory](docs/memory.md)

## Wright in action

**Inspect a model request.** Follow a failing test through the tool calls and see the results the model received. [Watch MP4](docs/assets/tour-context.mp4)

![Stepping through the calls behind a bug fix, from the system prompt to tool results and the reply](docs/assets/tour-context.gif)

**Fix two bugs and run the tests.** This DeepSeek V4 Pro run took 17 seconds and cost $0.006. [Watch MP4](docs/assets/demo.mp4)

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

Wright stores sessions locally under `~/.wright` and keeps model requests for 14 days by default. Your provider receives the context for each call, which can include code, tool output and [recalled memories](docs/memory.md).

Shell commands run in a sandbox by default. Some read-only commands run automatically. Edits and network access normally require [approval](docs/permissions.md).

## Documentation

[Getting started](docs/getting-started.md) · [User guide](docs/README.md) · [Configuration](docs/configuration.md) · [Troubleshooting](docs/troubleshooting.md)

[Contributing](CONTRIBUTING.md) · [Architecture](docs/architecture/README.md) · [MIT License](LICENSE)
