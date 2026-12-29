# Worktrees and changes

[User guide](README.md) · [简体中文](zh-CN/worktrees.md)

## Where will Wright edit files?

In a Git project, choose the environment when creating a Web session.

| Choice | Starting point | Good for |
|---|---|---|
| **Isolated worktree** | A new branch from the branch you choose, by default the current one | Two independent tasks in parallel |
| **Current checkout** | The files on disk, including uncommitted edits | Continuing work already in your editor |

Several sessions can be open in the current checkout, also in different Wrights, but they take turns: a message waits while another session works there, and Wright shows which one. `/cancel` removes a waiting message. A [work](works.md) that cannot change files does not wait, see [Use several at once](works.md#use-several-at-once). Outside Git, Wright uses the current directory. In a terminal, use `wright --ui tui --environment worktree` for an isolated session.

## Make a new worktree ready to run

An isolated worktree has only the files Git tracks: no `.env`, and no installed dependencies. When you create a session, choose **Isolated worktree**, then **Set up** next to it:

- **Files to copy:** files that Git ignores, written as in `.gitignore`, for example `.env*`. They are saved in `.worktreeinclude` in the project root, which Claude Code and Codex read too. Files that are not ignored and symbolic links are not copied.
- **Commands to run:** one per line, for example `npm install`. They are saved as `setup-worktree` in `.wright/worktrees.json`. When one fails, the rest do not run. `setup-worktree-unix` and `setup-worktree-windows` hold commands for one system. A `.cursor/worktrees.json` that the project already has works as it is.

The commands run in the new worktree, outside the sandbox. Their output opens the conversation, where the agent reads it too, so it can help when one fails. Your first message waits until they end. `$ROOT_WORKTREE_PATH` is the original project folder (`$env:ROOT_WORKTREE_PATH` in PowerShell on Windows).

Commands that come with a repository need your approval first, and again when they change. In a terminal, `wright worktrees` shows them, and `wright worktrees trust` or `wright worktrees distrust` answers.

## Switch branches

Click the branch name at the top to find, switch or create a branch. The project directory changes to it, for every session that works there. Uncommitted changes go along; if they conflict, nothing is switched. While a session is working in the directory, you have to wait for it.

A session in an isolated worktree keeps to its own branch and cannot switch this way.

## Move a session

Click the branch name at the top of an idle session:

- **Go on in a directory of its own** frees the project directory. The session goes on in its own directory and branch, with the uncommitted changes unless you leave them behind. The project directory returns to the branch it was on.
- **Move back to the project directory** switches the project directory to the session's branch and brings its uncommitted changes, so you can try them there. The project directory must have no uncommitted changes of its own.

The conversation continues, and moving back uses the same worktree. Ignored files such as `.env` stay where they are. If a move is not possible, Wright says why and leaves both directories as they were.

## Review before committing

Open **Changes**. The Git view includes everyone's uncommitted edits in this checkout. A partially staged file appears twice. Inspect both diffs and check **all staged changes** before committing. Discarding unstaged changes restores the index version and can delete new files.

![src/calc.py appears under both staged and unstaged changes. Only the staged portion will be committed.](assets/guides/worktrees.en.png)

**This session** compares recorded task writes with their earlier contents. If undo reports a conflict, inspect later edits before deciding what to restore. Closing keeps the worktree. Archiving can remove a clean worktree without new commits.

## Go through a review

Type `/review` to have the changes checked for bugs. The conversation then shows a **Code review** card with everything it found, worst first.

- **Walk through in changes** opens **Changes** and takes you from one finding to the next. Each stands under the line it is about, also after the code has moved.
- **Fix** writes the request into the message box, so you can add to it before you send it. **Fix all** does this for all that are still open.
- **Dismiss** puts a finding aside. Click its place on the card to bring it back.

A new review replaces the earlier one in **Changes**; the earlier card stays in the conversation.

## From the branch to a merged pull request

The top of **Changes** shows the branch, where it goes, and the next step:

- **Create PR** commits what is left if you want, pushes the branch, and opens the pull request on GitHub. **Write it for me** lets the small model write the title and description from the diff.
- The menu beside it offers **Push only** and **Merge into local main**. A local merge that would conflict changes nothing and names the files. **Resolve in chat** hands them to the agent.
- With a pull request open, you see its checks and unresolved comments. **Fix in chat** and **Address in chat** put a request into the message box with the failure logs or the comments attached. Nothing is sent until you press send. **Commit and push** then brings the fix to the pull request, and **Mark as resolved** closes a comment on GitHub.
- **Merge PR** merges on GitHub with the repository's default method. **Clean up** then removes the worktree and the local branch, brings the local main branch up to date, and archives the session.

Pull requests need the [GitHub CLI](https://cli.github.com), signed in with `gh auth login`. Pushing uses your own Git sign-in. Wright never force-pushes. Git hooks of the repository do not run for these pushes and commits. Pull requests from a fork to its original repository are not supported here yet: ask the agent for one instead.
