# Getting started

[User guide](README.md) · [简体中文](zh-CN/getting-started.md)

Install [uv](https://docs.astral.sh/uv/) and Git. Wright requires Python 3.10 or later. Run this once to install the `wright` command.

```bash
uv tool install git+https://github.com/lffzdd/wright
```

## Run your first task

1. Open a terminal in the project you want to work on. Run `wright`. You can close this terminal later: the console [goes on in the background](background.md).
2. Select **Connect a model**, or open **Settings → Models**, and add a provider key. Your first provider also sets the main model, which you can change in the **Models** tab. For ChatGPT or a custom server, see [Models](models.md).

   ![Expand DeepSeek in Settings → Models, enter the API key and select Save and verify](assets/guides/getting-started.en.png)

3. Start a session. In a Git repository, choose **Current checkout** if Wright should see uncommitted files. Otherwise, try an [isolated worktree](worktrees.md).
4. Ask *“Read the README and tell me how to run the tests. Cite the file and don't change anything.”* Compare the reply with the file. Under the reply, open **View model requests** to inspect the inputs.

To start with a task right away, write it on the command line: `wright "Why does the login test fail?"`. This also works with `--ui tui` and `--ui cli`. Add files with `--attach FILE`.

If you later ask Wright to run tests, check the command and directory before approving. On Windows 11, [initialize the sandbox](permissions.md) before running shell commands.

## Work only in the terminal

1. Run `wright --ui tui` in your project.
2. The first time, it asks for a provider. Paste its API key, or sign in to use a [ChatGPT plan](models.md). Then choose a model, which becomes the default. For Ollama or a custom server, choose the last entry and follow the steps it prints.
3. Say what you want done. `/model` changes the model later. If a key stops working, `/connect` replaces it without leaving the session.

The interface follows the language of your system. `/language en` or `/language zh-CN` changes it.

Type `/` for the commands, `@` to include a file and `/help` for the keys. `esc` or `ctrl+x` stops the current turn. `ctrl+c` clears the message or stops the turn, and pressing it twice quits. Messages you send during a turn wait in a queue. `/cancel` lists them with a number, and `/cancel 2` removes number 2. `/tasks` lists the commands and subagents running in the background, and `/tasks stop 1` stops number 1. `/tasks tell 1 also check the tests` tells subagent number 1 more.

To show Wright a screenshot, copy it and press `ctrl+v` (`alt+v` on Windows), or drop image files into the terminal. `[Image #1]` appears in your message; delete it to leave the image out. Over SSH the clipboard is out of reach, so save the image on that computer and use `/attach PATH`.

For a long message, press `ctrl+g` to write it in your own editor (`$VISUAL` or `$EDITOR`). Save and close the editor, and the text is back in the input line. To ask something else first, press `ctrl+s` in the full-screen terminal: it sets the message aside, and it returns after you send the next one, or when you press `ctrl+s` again. The up key goes through earlier messages, and `ctrl+r` searches them. Both also cover what you typed in this project's other terminal sessions. In the full-screen terminal, `ctrl+p` lists every command and key, and finds one by what it does: type `cost`, for example. Except for `ctrl+s` and `ctrl+p`, these keys work in `--ui tui` and `--ui cli`.

A long text you paste appears as `[Pasted text #1 +45 lines]`, and Wright gets all of it. One backspace removes it, and `ctrl+g` shows it in full.

`shift+tab` steps through the modes: ask before changes, edit files freely, plan only. The first two can be switched while Wright works, and so can the others with `/permission`, except plan. In `--ui cli`, `ctrl+c` stops a turn instead of `esc`.

In the full-screen terminal, `tab` moves to the conversation, and a click chooses an entry there. In it the up and down keys choose an entry, left and right close and open it, enter shows it on the whole screen (such as the output of a command, not only its last lines; `/` searches in it, `n` and `N` go to the next and the previous place) until you press `esc`, `shift+left` and `shift+right` jump between your messages, and `ctrl+y` copies the entry. Press `tab` again or type a letter to return to the message box. `page up` and `page down` scroll at any time. When Wright reads or searches several things in a row, they take one line that you can open. The plan stands above the message box while Wright works; `ctrl+t` shows or hides it. Once your message has scrolled away, it stays in one line at the top, and a click goes back to it.

`/rename TITLE` names the session, so you find it again in `/resume` and the web console. `/clear` starts a new session and keeps this one saved.

`/rewind` goes back to before an earlier message. That message and everything after it leave the conversation, and its text returns to the input line for you to change. In `--ui tui`, pressing `esc` twice in an empty input line opens the same list. If those turns changed files, Wright lists them and asks whether to restore them too. It leaves a file alone when it was also changed outside the conversation or has been committed.

Start a line with `!` to run a shell command yourself, for example `!git status`. It runs in your own shell, without approval or sandbox, and does not start the agent. The command and its output stay in the conversation, so your next message can refer to them. During a turn it waits in the queue, and `ctrl+x` stops it. Programs that need a keyboard, such as `vim`, belong in a terminal. `!` works the same way in the web console.

`/diff` lists the files this conversation changed. `/diff 2` shows the changes in file 2 and `/diff all` shows every one. `/copy` copies the last answer, `/copy 2` the one before it and `/copy all` the conversation. `/export` saves the conversation as a Markdown file in the project, or under the name you give. `/context` shows what fills the context, and the tokens and cost so far. `/blocks` shows [what the agent is put together from](blocks.md) and changes it for this conversation.

When a turn ends or needs your answer while the terminal is in the background, Wright notifies you: with a desktop notification in iTerm2, Ghostty, kitty, WezTerm and Warp, and with the terminal bell elsewhere and in tmux. Turn it off with `/settings set ui.terminal_notifications off`, or choose `bell`. The choice applies from the next start.

On leaving, Wright prints the command that continues the session.

If something does not work, run `wright --doctor`.

## Continue in a terminal

From the same project, run `wright --ui tui --resume` to choose a saved session or `wright --ui cli -c` for the latest checkpoint. `wright -c` and `wright --resume SESSION_ID` open it in the Web console. Use `wright --help` for all options.

A session can stay open in several places. If it is running in another Wright, such as the Web console or a second terminal, you join it there: both show the same conversation, and you can send messages, stop the turn, change the model and answer approvals from either. The first answer counts. Leaving one place does not affect the others. If the Wright that ran the session exits, one of the remaining ones continues it. A turn that was in progress is marked as interrupted and not run again; send a message to go on.

To go a different way without changing the original, add `--fork-session` to `--resume` or `--continue`. Wright copies the conversation into a new session.

Use `--workspace DIR` to select a project and `--model MODEL` to override the default model. Try [checking a saved rule in a new session](memory.md).

## Notebooks, PDFs and images

Name the file in your request, for example *“Plot the monthly totals in `sales.ipynb` and explain the result.”*

- **Files from elsewhere**: drop them into the web console, or use `/doc PATH` in a terminal. Any type works, up to 40 MB each. Wright gets its own copy in the session's temporary folder, so your original stays as it is.
- **Jupyter notebooks**: Wright sees each cell with its output, charts included, and changes, adds or removes single cells. The rest of the file stays as it was. Replacing a code cell clears its old output. Ask Wright to run the notebook if you want new results; that needs Jupyter in your project's environment. Permission rules for `edit` hold for notebooks too.
- **PDFs**: Wright reads the text, page by page. The model also sees a picture of each page with hardly any text, such as a scan. Ask Wright to look at the pages when charts or layout matter. Files up to 100 MB work; one that needs a password to open does not.
- **Images**: the model sees the picture. PNG, JPEG, WebP, GIF (its first frame), BMP, TIFF and AVIF work. Wright sends large screenshots and photos in a smaller size, so that no provider refuses them. A model that takes text only is told that a picture was left out, and the conversation goes on.

## Update or remove Wright

```bash
wright update
```

This installs the newest release, checks that it starts, and puts the old version back if it does not. `wright update --check` only shows what is new, and `wright update --back` returns to the version you had before. Restart Wright afterwards. The Web console does the same in **Settings → About**.

Wright asks GitHub once a day whether there is a newer version and mentions it at the start. It never updates by itself. Turn the question off in **Settings → About**, or with `WRIGHT_UPDATE_CHECK=0`.

After going back, an older version may not open sessions that the newer one saved. They stay on disk and open again once you update.

`uv tool uninstall wright` removes the command. Sessions, memories and settings stay in `~/.wright`. Delete that folder as well to remove them.
