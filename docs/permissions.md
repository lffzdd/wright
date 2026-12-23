# Approvals and shell isolation

[User guide](README.md) · [简体中文](zh-CN/permissions.md)

Wright asks before it changes files, runs commands that could have side effects or goes online. This page explains what you are approving and how to change the defaults.

## Review a request

An approval card shows the file or command, the directory it runs in and whether it needs the network. Then choose how far the approval reaches.

- **Allow once** covers only this action.
- A **session** approval lets the same kind of action run again in this session, also after you resume it. For file edits you can pick a folder, such as all of `src/`.
- A **project** approval, under **More options**, also covers the project's other sessions and worktrees.

In `wright --ui cli`, answer with a number, `y` to allow once or `n` to refuse. Any other text asks again. Text typed before the request appeared does not count, and `ctrl+c` refuses.

Approving a program such as `python` with any arguments lets it run any script. Approve the exact command when you can.

![Review the proposed edit to src/calc.py and choose between one edit and a session grant for src/](assets/guides/permissions.en.png)

## Choose what runs without asking

In **Settings → Permissions**, choose the default for new sessions. The selector under the message box changes it for the current session.

| Setting | Runs without asking | Still asks |
|---|---|---|
| **Ask before changes** (`default`) | Reading project files. Read-only sandbox commands such as `ls`, `grep` and `git status` | File edits, other commands, network access |
| **Auto-approve file edits** (`acceptEdits`) | The above, plus file edits inside the project | Commands and network access |
| **Auto-approve in-project edits and sandboxed commands** (`bypass`) | The above, plus sandbox commands | Commands on your own system, and `rm`, `sudo` and `git push` |

Switching a sandbox session to the last setting also allows network access for that session. You can revoke it on the session's permission page. Rules you add under **Settings → Permissions**, such as a rule that always asks before `terraform destroy`, apply in every mode.

## Where commands run

Commands run in a **sandbox** by default. A sandboxed command can change files only in the project and in folders you have approved, and it needs your approval to go online. In **host** mode, commands run with your own account's access to files and the network, so every host command needs approval. A [worktree](worktrees.md) keeps edits apart from your checkout but is not a security boundary.

On macOS, tests that start a local server fail in the sandbox. Turn on **Settings → Permissions → Local servers** to let sandboxed commands listen on `localhost`. They can then also reach every other service on your computer, so it is off by default.

If a tool call would put a private [memory](how-memory-works.md#what-can-leave-the-machine) into a file, a commit or a network request, Wright asks first. Read the preview before allowing it.

## Pushes and pull requests

Sandboxed commands cannot use your Git or GitHub sign-in. When the agent wants to push the current branch or open a pull request, Wright does it outside the sandbox after you approve. The approval shows the address, branch and commits, and for a pull request also the repository, base, title and full text. If any of that changes before it is sent, nothing is sent.

Every push and pull request asks, in every mode. You cannot save the answer, and [scripts](scripting.md) are refused. Wright never force-pushes, deletes branches or pushes tags. It pushes to `https://` and SSH addresses only. Pull requests need [`gh`](https://cli.github.com/), signed in with `gh auth login`.

## Check that the sandbox works

Run `wright --sandbox-status`. On Windows 11 with [MXC ProcessContainer support](https://github.com/microsoft/mxc/blob/main/docs/backends/process-container/os-version-support.md), use PowerShell 7 (required on ARM64, with Windows PowerShell 5.1 as a fallback on x64 if it passes setup). Install Node.js 24.21 or later in the 24.x line, or Node.js 26.8 or later, with npm. Run `wright --sandbox-setup` to install the Microsoft SDK and check PowerShell. If you have legacy sandbox accounts, run `wright --sandbox-cleanup` first. Commands stay blocked until setup succeeds. On Windows, allowing sandbox network access opens the whole network. For other problems, see [Troubleshooting](troubleshooting.md).
