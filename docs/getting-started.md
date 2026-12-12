# Getting started

[User guide](README.md) · [简体中文](zh-CN/getting-started.md)

Install [uv](https://docs.astral.sh/uv/) and Git. Wright requires Python 3.10 or later. Run these commands once to install the `wright` command.

```bash
git clone https://github.com/lffzdd/wright.git
cd wright
uv tool install .
```

## Run your first task

1. Open a terminal in the project you want to work on. Run `wright`. Keep this terminal open while using the local Web console.
2. Open **Settings → Models**, add a provider key and pick a model. For ChatGPT or a custom server, see [Models](models.md).

   ![Expand DeepSeek in Settings → Models, enter the API key and select Save and verify](assets/guides/getting-started.en.png)

3. Start a session. In a Git repository, choose **Current checkout** if Wright should see uncommitted files. Otherwise, try an [isolated worktree](worktrees.md).
4. Ask *“Read the README and tell me how to run the tests. Cite the file and don't change anything.”* Compare the reply with the file. Under the reply, open **View model requests** to inspect the inputs.

If you later ask Wright to run tests, check the command and directory before approving. On Windows 11, [initialize the sandbox](permissions.md) before running shell commands.

## Continue in a terminal

Close the active session first. From the same project run `wright --ui tui --resume` to choose a saved session or `wright --ui cli -c` for the latest checkpoint. Use `wright --help` for all options.

Use `--workspace DIR` to select a project and `--model MODEL` to override the default model. Try [checking a saved rule in a new session](memory.md).
