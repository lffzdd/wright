# Getting started

[User guide](README.md) · [简体中文](zh-CN/getting-started.md)

Install [uv](https://docs.astral.sh/uv/) and Git. Wright requires Python 3.10 or later. Run this once to install the `wright` command.

```bash
uv tool install git+https://github.com/lffzdd/wright
```

## Run your first task

1. Open a terminal in the project you want to work on. Run `wright`. Keep this terminal open while using the local Web console.
2. Open **Settings → Models**, add a provider key and pick a model. For ChatGPT or a custom server, see [Models](models.md).

   ![Expand DeepSeek in Settings → Models, enter the API key and select Save and verify](assets/guides/getting-started.en.png)

3. Start a session. In a Git repository, choose **Current checkout** if Wright should see uncommitted files. Otherwise, try an [isolated worktree](worktrees.md).
4. Ask *“Read the README and tell me how to run the tests. Cite the file and don't change anything.”* Compare the reply with the file. Under the reply, open **View model requests** to inspect the inputs.

If you later ask Wright to run tests, check the command and directory before approving. On Windows 11, [initialize the sandbox](permissions.md) before running shell commands.

## Continue in a terminal

A session can be open in only one place at a time, so close it in the Web console first. From the same project, run `wright --ui tui --resume` to choose a saved session or `wright --ui cli -c` for the latest checkpoint. Use `wright --help` for all options.

Use `--workspace DIR` to select a project and `--model MODEL` to override the default model. Try [checking a saved rule in a new session](memory.md).

## Update or remove Wright

Run `uv tool upgrade wright` to install the latest version, and `uv tool uninstall wright` to remove the command. Sessions, memories and settings stay in `~/.wright`. Delete that folder as well to remove them.
