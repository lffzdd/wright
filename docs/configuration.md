# Configuration

[User guide](README.md) · [简体中文](zh-CN/configuration.md)

## Choose where a setting applies

| Location | What to put there |
|---|---|
| `~/.wright/settings.json` | Personal defaults for new sessions |
| `.wright/settings.json` in a project | Supported project preferences such as document search paths |
| `~/.wright/AGENTS.md` | Your own [instructions](#give-standing-instructions) for every project |
| System keychain, or `~/.wright/.env` | [Provider keys](models.md#where-keys-are-kept) |
| `~/.wright/providers.json` | [Provider endpoints](models.md) and model IDs |
| `~/.wright/mcp.json` | [MCP servers](mcp.md) |
| `~/.wright/skills/` | [Skills](skills.md) shared across projects |
| `~/.wright/agents/` | [Subagents](subagents.md) shared across projects |
| `~/.wright/projects/<id>/` | Sessions, traces and scheduled tasks |
| `~/.wright/worktrees/<id>/<session>/` | [Session worktrees](worktrees.md) |

For ordinary settings, command-line flags take precedence over environment variables, then allowed project settings, user settings and built-in defaults. A resumed session keeps its selected model unless you pass `--model`. Set `WRIGHT_HOME` to change the user data directory.

## Adjust defaults

Merge the sections you need into your user settings. This example disables automatic titles, keeps request logs for three days and searches project documentation.

```json
{
  "session": { "auto_title": false },
  "logging": { "request_days": 3 },
  "knowledge": { "enabled": true, "paths": ["docs", "README.md"] }
}
```

Start a new session to check the result. Set `logging.request_days` to `0` to stop recording new model requests. Set `memory.enabled` to `false` to disable normal memory recall and collection. [Existing memories](memory.md) remain available for review.

See the [settings table](architecture/settings.md#keys) for types and environment overrides.

## Language servers: errors after an edit, and finding symbols

When a language server for a file is installed, Wright checks every edit with it. The model sees the errors the edit caused, also in other files it has edited, and can fix them right away. Errors that were there before are not reported. The errors also appear on the edit's card.

The model can also ask the server questions with the `code_lookup` tool: where a function is defined, who uses it, what its type is. Unlike a text search, this tells apart different things with the same name. A new session gets the tool when a server for one of the project's languages is installed.

| Language | Language server |
|---|---|
| Python | `basedpyright` or `pyright` |
| TypeScript, JavaScript | `typescript` 7 or newer, or `typescript-language-server` with an older one |
| Go | `gopls` |
| Rust | `rust-analyzer` |
| C, C++ | `clangd`, with a `compile_commands.json` |

[Plugins](plugins.md) add more languages. Install the server in the project (`.venv` or `node_modules`) or anywhere in `PATH`. `wright --doctor` lists what it finds. The server runs in the sandbox without network access and cannot change your project. On Windows this does not work yet. Set `tools.check_edits` to `false` to turn the check off, and add `code_lookup` to `tools.disabled` to take the tool away.

## Give standing instructions

Write what the agent should always know in an `AGENTS.md` file: how to run the tests, which style to follow, what to leave alone. Wright checks these files at the start of every turn, so a change counts from your next message. Subagents and scheduled tasks get them too. They are read from general to specific:

1. `~/.wright/AGENTS.md`, for all your projects.
2. `AGENTS.md` in the project. If you open a directory inside a Git repository, the ones above it up to the top of the repository count too.
3. `AGENTS.local.md` next to it, for what only concerns you. Add it to `.gitignore`.
4. `AGENTS.md` in subdirectories. The agent sees where they are and reads one before it changes files there.

A directory that has no `AGENTS.md` is read from its `CLAUDE.md` or `.claude/CLAUDE.md`, so a project set up for Claude Code works as it is. If it has both, only `AGENTS.md` counts. `CLAUDE.local.md` works like `AGENTS.local.md`. The files in `.claude/rules/` count as well; when one names `paths` at the top, the agent reads it before it changes a matching file.

To include another file, write `@` and its path outside code, at the start of a line or after a space, for example `See @docs/style.md`. The path is relative to the file you write it in, and the included file can include others, up to four levels deep. Files of a project include only files inside the repository, and never `.env` or other credential files. Your personal file can include files from anywhere, for example `@~/notes/style.md`. HTML comments are left out, so use them for notes to other people.

Where two disagree, the more specific one wins. Wright cuts each file at 20,000 characters. Included files and rules together may have 40,000; past that, the agent is told which file is missing so that it can read it. The agent cannot change your personal file. Edit it yourself, or open it from the file list in the Web console settings.

## Run a hook

The [hook example](../examples/lifecycle-hooks.example.json) shows how to run checks before a tool call or when the agent stops. The script names are placeholders. Supply your own reviewed scripts and remove unused entries. Run `wright --hooks-config /absolute/path/to/hooks.json` to enable the file once, or set `hooks.config` to its path in `~/.wright/settings.json` to use it in every session. In `matcher`, separate several tools with `|`, for example `edit|write`; `*` stands for any text.

A file in the format of Claude Code works too, so you can name `~/.claude/settings.json` itself. Its hooks see their own tool names, such as `Bash`. Events that Wright does not have, such as `Notification`, are skipped.

### Hooks that a repository brings along

A repository can carry hooks in `.claude/settings.json`, `.claude/settings.local.json` or `.wright/hooks.json`. They do not run until you approve them. Wright shows the commands when you open the project, and you answer once for all of them:

- **Web console:** choose **Run them** or **Don't run** above the message box. Settings shows them later, where you can change the answer.
- **Terminal:** enter `/hooks` to look at them, then `/hooks trust` or `/hooks distrust`. The open session follows at once.
- **Outside a session, for example before `wright -p` or in an editor:** run `wright hooks`, then `wright hooks trust` or `wright hooks distrust` in the project folder.

Wright remembers the answer for the project, including the worktrees that Wright makes for it, and asks again when the repository changes the hooks. In CI, set `WRIGHT_TRUST_PROJECT_HOOKS=1` (`hooks.trust_project`) to run them without asking; use it only for repositories you trust.

Hooks run locally, outside the sandbox and without a separate tool approval. Inspect the commands before enabling them.
