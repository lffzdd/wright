# Wright

[![CI](https://github.com/lffzdd/wright/actions/workflows/ci.yml/badge.svg)](https://github.com/lffzdd/wright/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

English · [简体中文](README.zh-CN.md)

**An open-source coding agent that remembers, and shows its work.** Wright reads,
edits and runs code in your project from a local Web console or the terminal. It
carries what you tell it across sessions, works with any model that supports function
calling, and lets you inspect every request it sends to the model.

![Wright fixing two bugs and running the tests in the Web console](docs/assets/demo.gif)

<sub>Real run with DeepSeek V4 Pro: 17 seconds, $0.006. [MP4](docs/assets/demo.mp4)</sub>

> **Status:** early and under active development. Expect breaking changes.

## Why Wright

- **Memory you can audit.** Preferences and project rules carry over between
  sessions. Each fact records whether you said it or the agent inferred it, facts
  taken from tool output stay in quarantine until you confirm them, and personal
  details need your approval before they go into files, commands or network requests.
- **Any model, low cost.** OpenAI, Anthropic, Google, DeepSeek, Zhipu and Qwen are
  built in; any OpenAI- or Anthropic-compatible endpoint can be added, and a ChatGPT
  plan works via `--chatgpt-login`.
- **Nothing hidden.** Step through every model request: system prompt, tools,
  history, reply and token count.
- **Parallel sessions.** Each Web session can run in its own Git worktree and branch;
  review and commit from the Changes panel.
- **Safe by default.** Edits, commands and network access ask first, shell commands
  run in a sandbox, and settings, MCP servers and hooks from a cloned repository are not trusted.

Also: sub-agents, background commands, schedules, MCP, skills,
hooks and search over your own docs.

## Quick start

Requires Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/lffzdd/wright.git
cd wright
uv tool install .
```

Run `wright` in your project. In the Web console that opens, go to **Settings →
Models**, paste an API key and pick a model.

## Tour

**Memory across sessions**, with personal details kept out of your code.
([MP4](docs/assets/tour-memory.mp4))

![Saving a project rule and an email, using the rule in a new session, and blocking the email from a file](docs/assets/tour-memory.gif)

**Inspect every model call.** ([MP4](docs/assets/tour-context.mp4))

![Stepping through the model requests of a session](docs/assets/tour-context.gif)

**Run tasks in parallel**, each in its own worktree. ([MP4](docs/assets/tour-parallel.mp4))

![Two sessions working in parallel worktrees, then committing one](docs/assets/tour-parallel.gif)

**Fork or rewind** from any message. ([MP4](docs/assets/tour-fork.mp4))

![Forking a session and editing an earlier message](docs/assets/tour-fork.gif)

<table>
  <tr>
    <td width="50%"><img src="docs/assets/web-approval.png" alt="Wright asking for approval before editing a file"></td>
    <td width="50%"><img src="docs/assets/subagents.png" alt="Two subagents reviewing code in parallel"></td>
  </tr>
  <tr>
    <td align="center"><sub>Approval before edits, commands and network calls</sub></td>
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

## How memory works

![Three kinds of memory (facts, episodes, commitments) across three spaces (global, project, personal topic), each entry tagged with where it came from](docs/assets/memory.svg)

Wright keeps three kinds of memory: **facts** (what is true), **episodes** (what
happened in a turn) and **commitments** (what it promised to do or remind you of).
Each lives in a space: **global** for things about you, **project** for this
repository, or a **personal topic** you open yourself. Episodes always belong to a
project.

- **Every entry knows its source.** Rules, not the model, decide whether you said it,
  the agent inferred it, or a tool returned it. Facts from tools wait in quarantine
  until you confirm them; credentials are never stored.
- **Recall is budgeted.** Pinned and indexed facts are sent as a block built once per
  session, so the prompt cache stays warm; each turn adds up to five more facts and
  three past episodes.
- **Nothing private leaks.** Personal details from memory need your OK before they go
  into a file, a command or a network request.
- **It tidies itself.** Facts are promoted or demoted by use, old episodes are
  compressed, and every change can be undone. Forgetting really deletes.

Full design: [docs/memory.md](docs/memory.md).

## Usage

| Command | Interface |
|---|---|
| `wright` | Web console on `127.0.0.1` |
| `wright --ui tui` | Terminal UI |
| `wright --ui cli` | Plain REPL |
| `wright --ui headless` | Runs scheduled jobs, no UI |

Common flags: `--workspace DIR`, `-c` / `--resume [ID]`, `--model MODEL`,
`--environment worktree`. See `wright --help`.

## Configuration

Everything is set in **Settings**: providers and keys, default models, web search,
MCP servers and permissions. Provider keys can also come from environment variables
such as `DEEPSEEK_API_KEY`.

Wright keeps its state under `~/.wright` and never writes into your repository:

| Path | Contents |
|---|---|
| `~/.wright/.env`, `settings.json` | Keys and settings |
| `~/.wright/projects/<id>/` | Sessions, traces, scheduled jobs |
| `~/.wright/worktrees/<id>/<session>/` | Session worktrees |
| `~/.wright/mcp.json`, `skills/` | MCP servers and skills (also per project in `.wright/`) |

Examples are in [`examples/`](examples/). More in [settings](docs/settings.md) and
[models and providers](docs/models-and-providers.md).

## Development

```bash
uv sync
uv run pytest -q
uv run ruff check src tests
uv run lint-imports --no-cache
```

Browser end-to-end tests (opt-in):

```bash
uv sync --group e2e && uv run playwright install chromium
WRIGHT_E2E_WEB=1 uv run pytest tests/e2e_web
```

The Web console source is in `web/` (`npm ci && npm run build`). Contributor notes are
in [AGENTS.md](AGENTS.md).

## License

MIT
