# Troubleshooting

[User guide](README.md) · [简体中文](zh-CN/troubleshooting.md)

Start with `wright --doctor`. It checks the installation, settings, model credentials, sandbox and MCP files, and says what needs fixing. It does not contact any provider, so a key it finds can still be wrong. The exit code is 1 when something must be fixed.

## Wright will not start

- **Command not found.** Run `uv tool list`. If Wright is installed, run `uv tool update-shell` and open a new terminal. Otherwise repeat the [installation](getting-started.md).
- **No browser window.** Run `wright --no-open` and open the printed address locally. Use a fresh address after restarting. Avoid sharing the URL.
- **A session is open in another Wright that does not answer.** The message names the process. End it if it hangs, then open the session again, or continue in a copy with `--fork-session`. Leave lock files alone.
- **A session is open in another version of Wright.** After an update, restart the Wrights that were still running.

## A task will not run

- **No model is set.** Follow the printed steps, or see [Work only in the terminal](getting-started.md#work-only-in-the-terminal).
- **No model or authentication failed.** Verify the provider is enabled, the endpoint is correct and the model belongs to it. Check [credential precedence](models.md) and any `--model` override.
- **Shell unavailable.** Run `wright --sandbox-status` and follow the [setup instructions](permissions.md). On Windows 11 check MXC support, Node.js and PowerShell. Only legacy account cleanup needs administrator approval.
- **A message stays queued.** Another session is working in the same directory, and Wright names it. Wait, stop that turn, or use a separate [worktree](worktrees.md).
- **Schedule idle.** Check the switch, [host process](schedules.md) and history in the originating session.

## Something is missing

- **MCP tools.** Enter `/mcp` to see why a server is not usable and what to do. See [MCP servers](mcp.md#see-the-state-and-connect-again).
- **Local edits.** An isolated worktree starts from `HEAD`. Check the session directory before changing files.
- **Model requests.** Check [logging.request_days](configuration.md). Increasing retention cannot recover expired requests.
- **New skill or memory.** Verify its project and start a fresh session. For skills, check that the folder matches the name in [SKILL.md](skills.md).

When reporting a problem, include your OS, interface, steps and redacted error. Remove keys, sign-in URLs, private prompts and source code from logs or screenshots.
