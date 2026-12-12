# Configuration

[User guide](README.md) · [简体中文](zh-CN/configuration.md)

## Choose where a setting applies

| Location | What to put there |
|---|---|
| `~/.wright/settings.json` | Personal defaults for new sessions |
| `.wright/settings.json` in a project | Supported project preferences such as document search paths |
| `~/.wright/.env` | Provider credentials |
| `~/.wright/providers.json` | [Provider endpoints](models.md) and model IDs |
| `~/.wright/mcp.json` | [MCP servers](mcp.md) |
| `~/.wright/skills/` | [Skills](skills.md) shared across projects |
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

## Run a hook

The [hook example](../examples/lifecycle-hooks.example.json) shows how to run checks before a tool call or when the agent stops. The script names are placeholders. Supply your own reviewed scripts and remove unused entries. Run `wright --hooks-config /absolute/path/to/hooks.json` to enable the file. Hooks run locally without a separate tool approval. Inspect the commands before enabling them.
