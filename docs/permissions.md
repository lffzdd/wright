# Approvals and shell isolation

[User guide](README.md) · [简体中文](zh-CN/permissions.md)

## Review a request

Check the target file or command, directory and network access. Approve once for a single action. A session grant can still apply after resuming. A project grant can cover other sessions and worktrees. Granting an interpreter any arguments also allows it to run scripts.

![Review the proposed edit to src/calc.py and choose between one edit and a session grant for src/](assets/guides/permissions.en.png)

## Choose defaults

Open **Settings → Permissions** for new sessions. Explicit restrictions still apply.

| Mode | What changes |
|---|---|
| `default` | In-scope reads and some offline read-only sandbox commands can run automatically. Edits normally ask. |
| `acceptEdits` | In-scope file edits are automatic. Commands still follow command rules. |
| `bypass` | Also approves eligible sandbox commands. Switching to this mode in a sandbox session enables session network access. Review the network switch separately. |

The default shell runs in a sandbox. Host commands use your account's file and network access and still require approval under `bypass`. A [worktree](worktrees.md) separates edits only. Protected [memories](memory.md) have additional checks before tool calls. Review the preview before permitting a disclosure.

## Check shell availability

Run `wright --sandbox-status`. On Windows 11, run `wright --sandbox-setup` once and follow the administrator prompt, then check again. Until initialization succeeds shell execution stays blocked. On Windows, approving sandbox network access can allow the whole network. For a failure, see [Troubleshooting](troubleshooting.md).
