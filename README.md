# Wright

[![CI](https://github.com/lffzdd/wright/actions/workflows/ci.yml/badge.svg)](https://github.com/lffzdd/wright/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

English · [简体中文](README.zh-CN.md)

**A coding agent for your terminal and browser.** Point Wright at a project, describe
the task, and it reads code, edits files, runs commands, searches the web and calls
MCP tools until the job is done — asking before anything risky.

![Wright fixing two bugs and running the tests in the Web console](docs/assets/demo.gif)

<sub>A real run with DeepSeek V4 Pro: it finds two bugs, asks before editing and before
running the tests, and gets them passing in 17 seconds. Only the model's thinking is
sped up (2×). [Watch as MP4](docs/assets/demo.mp4).</sub>

## Why Wright

- **Bring any model.** OpenAI, Anthropic, Google, DeepSeek, Zhipu and Qwen are built
  in, and any OpenAI- or Anthropic-compatible endpoint (OpenRouter, Ollama, a company
  gateway) can be added. Switch models mid-session; use a ChatGPT plan with
  `--chatgpt-login`.
- **A real workspace, not just a prompt.** The local Web console shows every tool
  call, the diff, context usage and pending approvals side by side. Prefer the
  keyboard? The same runtime powers a terminal UI and a plain CLI.
- **Parallel tasks that don't collide.** In a Git project each Web session runs in its
  own worktree and branch, so you can run several tasks at once and review each one
  separately.
- **Safe by default.** Writes, commands and network access ask first; shell commands
  run in a native sandbox; settings, MCP servers and hooks from a cloned repository
  are not trusted. When anything is uncertain, Wright refuses rather than guesses.
- **Work that keeps going.** Delegate to sub-agents, run long commands in the
  background, and schedule recurring jobs that a headless host runs and that are
  never silently replayed after a crash.
- **Extensible.** MCP servers, skills, lifecycle hooks, long-term memory and a local
  knowledge search over your own docs.

## Quick start

Requires Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone git@github.com:lffzdd/wright.git
cd wright
uv tool install .
```

Add an API key for any provider to `~/.wright/.env`:

```bash
DEEPSEEK_API_KEY=sk-...
```

Then start Wright in your project:

```bash
cd /path/to/your/project
wright
```

The Web console opens in your browser. Pick a model from the model picker and start
typing. To run without installing, use `uv run --directory /path/to/wright wright`.

## Tour

**See exactly what the model saw.** The Context panel breaks every request down by system prompt, tools and turns, and you can step through each model call with its reply, thinking and tool calls. ([MP4](docs/assets/tour-context.mp4))

![Stepping through the model requests of a session](docs/assets/tour-context.gif)

**Run tasks side by side.** Each session can get its own Git worktree and branch, so two agents edit the same project without touching each other's files. Review the result in Changes and commit it from there. The wait is sped up 5×. ([MP4](docs/assets/tour-parallel.mp4))

![Two sessions working in parallel worktrees, then committing one](docs/assets/tour-parallel.gif)

**Branch off or rewind.** Fork a conversation into a new session from any reply, or edit an earlier message and resend it; Wright tells you which file changes the rewind leaves in place. ([MP4](docs/assets/tour-fork.mp4))

![Forking a session and editing an earlier message](docs/assets/tour-fork.gif)

<table>
  <tr>
    <td width="50%"><img src="docs/assets/subagents.png" alt="Two subagents reviewing code in parallel"></td>
    <td width="50%"><img src="docs/assets/ask-user.png" alt="The agent asking which option to take"></td>
  </tr>
  <tr>
    <td align="center"><sub>Subagents work in parallel and report back</sub></td>
    <td align="center"><sub>When a request is ambiguous, the agent asks</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/schedules.png" alt="The Schedules page with a daily test run"></td>
    <td width="50%"><img src="docs/assets/memory.png" alt="The Memory page with facts and episodes"></td>
  </tr>
  <tr>
    <td align="center"><sub>Schedules keep running work without you</sub></td>
    <td align="center"><sub>Memory you can read, search and edit</sub></td>
  </tr>
</table>

## Interfaces

| Command | What you get |
|---|---|
| `wright` | Local Web console on `127.0.0.1`, with sessions, diffs and settings |
| `wright --ui tui` | Full-screen terminal UI (`/new`, `/resume`, `/model`, `/language`) |
| `wright --ui cli` | Plain text REPL |
| `wright --ui headless` | Host that runs scheduled jobs, no UI |

Useful flags:

| Flag | Effect |
|---|---|
| `--workspace DIR` | Project to work on (default: current directory) |
| `-c`, `--resume [ID]` | Continue the last session, or choose one |
| `--model MODEL` | Override the configured model |
| `--mode general` | Read-only analysis, no file writes or commands |
| `--environment worktree` | Run a new session in its own Git worktree |
| `--execution-mode host` | Run shell commands without the sandbox |

Run `wright --help` for the full list.

<table>
  <tr>
    <td width="50%"><img src="docs/assets/web-approval.png" alt="Wright asking for approval before editing a file"></td>
    <td width="50%"><img src="docs/assets/tui.png" alt="The same session in the terminal UI"></td>
  </tr>
  <tr>
    <td align="center"><sub>Every edit, command and network call can require approval</sub></td>
    <td align="center"><sub>The same session, resumed in the terminal UI</sub></td>
  </tr>
</table>

## Models and configuration

Set a provider key (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, …)
and the model picker lists that provider's current models. Other endpoints are added
in **Settings → Models**. Models must support native function calling.

To fix a default model, put it in `~/.wright/settings.json`:

```json
{
  "llm": { "model": "deepseek-v4-pro" }
}
```

Web search is enabled when `TAVILY_API_KEY` or `BRAVE_API_KEY` is set; `web_fetch`
and `http_request` are always available.

A project's own `.wright/settings.json` and `.env` may only choose the model and
supply API keys. Everything else there is ignored, because a cloned repository or a
sandboxed command can write those files.

More: [models and providers](docs/models-and-providers.md) ·
[all settings](docs/settings.md)

## Where things live

Wright never writes its state into your repository.

| Path | Contents |
|---|---|
| `~/.wright/.env`, `settings.json` | API keys and user settings |
| `~/.wright/projects/<id>/` | Sessions, traces, scheduled jobs |
| `~/.wright/worktrees/<id>/<session>/` | Per-session Git worktrees |
| `~/.wright/memory/` | Long-term memory |
| `~/.wright/mcp.json`, `{project}/.wright/mcp.json` | MCP servers |
| `~/.wright/skills/`, `{project}/.wright/skills/` | Skills |

Sample skills and an `mcp.json` template are in [`examples/`](examples/). Project MCP
servers only start with `--trust-project-mcp`.

## How it works

![Wright's four layers: interfaces, application, domain and infrastructure](docs/assets/architecture.svg)

Wright talks to models through native function calling. Each turn, the model either
answers or asks for tools; Wright checks each call against the permission policy,
runs it (in the sandbox for shell commands) and returns the result with its original
call ID. Permissions, concurrent tools, checkpoints, memory and scheduling all live in
the runtime, not in the prompt.

The code is split into four layers with a one-way dependency rule, checked in CI:
interfaces only reach the application layer, the application layer works against
domain models and gateway interfaces, and infrastructure (model clients, tools,
sandbox, storage) implements those gateways.

## Documentation

| Topic | Doc |
|---|---|
| Permissions, approvals and sandbox | [permissions.md](docs/permissions.md) |
| Settings and environment variables | [settings.md](docs/settings.md) |
| Model providers, keys and routing | [models-and-providers.md](docs/models-and-providers.md) |
| Web console, worktrees and interface language | [web-console.md](docs/web-console.md) |
| Tool-calling protocol | [native-tool-calling.md](docs/native-tool-calling.md) |
| Sub-agents | [multiagent-control-plane.md](docs/multiagent-control-plane.md) |
| Agent and shell tasks | [unified-task-runtime.md](docs/unified-task-runtime.md) |
| Scheduled jobs and restart safety | [long-running-autonomy.md](docs/long-running-autonomy.md) |
| Long-term memory | [memory.md](docs/memory.md) |
| Skills and knowledge search | [skills-and-knowledge.md](docs/skills-and-knowledge.md) |
| Lifecycle hooks and traces | [lifecycle-hooks-and-traces.md](docs/lifecycle-hooks-and-traces.md) |
| Windows | [windows.md](docs/windows.md) |

## Development

```bash
uv sync
uv run pytest -q
uv run ruff check src tests
uv run lint-imports --no-cache
uv run python scripts/smoke_agent.py
```

Browser end-to-end tests drive the real Web console against a scripted model. They
are opt-in:

```bash
uv sync --group e2e
uv run playwright install chromium
WRIGHT_E2E_WEB=1 uv run pytest tests/e2e_web
```

The Web console source is in `web/`; after changing it, run `npm ci && npm run build`
there. Architecture rules and contributor notes are in [AGENTS.md](AGENTS.md).

Wright originally used a custom JSON ReAct loop; that version is kept at the
`legacy-json-react` tag, and sessions saved by it must be opened there. See
[native-tool-calling.md](docs/native-tool-calling.md).

## License

MIT
