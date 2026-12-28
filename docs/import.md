# Import from Claude Code or Codex

[User guide](README.md) · [简体中文](zh-CN/import.md)

Wright can take over your settings and recent conversations. It only reads the files of the other tool and never changes them. Whatever Wright already has stays as it is.

In your project, run:

```bash
wright import
```

You see what would be imported and what would not, with the reason, before you agree. `--dry-run` only shows the list. Name one tool with `wright import claude` or `wright import codex`, and one kind with `--only`, for example `--only sessions`.

In the Web console, open **Settings → General → Import** and tick what you want.

## What is imported

| | From Claude Code | From Codex |
|---|---|---|
| Your instructions | `~/.claude/CLAUDE.md` | `~/.codex/AGENTS.md` |
| Permission rules | your settings, and this project's | `~/.codex/rules` |
| MCP servers | yours, and those you added for this project | `config.toml` |
| Hooks | your settings | `config.toml` or `hooks.json` |
| Skills and commands | `skills`, `commands` | `skills`, `prompts`, `~/.agents/skills` |
| Subagents | `agents` | `agents` |
| Conversations | the last 30 days, up to 50 | the last 30 days, up to 50 |

A project's own `CLAUDE.md`, `AGENTS.md`, `.mcp.json`, and skills in `.claude` need no import: Wright reads them where they are.

An MCP server may hold a key in its settings. It is copied with the server.

## Conversations

A conversation goes to the project it belongs to, at the time it was last used, and you can go on with it. The tool calls are kept, with long and old results shortened. Images are not. The model is told that files may have changed since.

If you go on with it in the other tool, importing again brings it up to date, unless you also used it in Wright.

## What is not imported

Your choice of model and approval mode, environment variables, and plugins are left out. Install plugins with [`wright plugin`](plugins.md). A rule that Wright cannot express exactly is left out too, and you are asked instead.
