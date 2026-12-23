# Worktrees and changes

[User guide](README.md) · [简体中文](zh-CN/worktrees.md)

## Where will Wright edit files?

In a Git project, choose the environment when creating a Web session.

| Choice | Starting point | Good for |
|---|---|---|
| **Isolated worktree** | A new branch from the current `HEAD` | Two independent tasks in parallel |
| **Current checkout** | The files on disk, including uncommitted edits | Continuing work already in your editor |

Several sessions can be open in the current checkout, also in different Wrights, but they take turns: a message waits while another session works there, and Wright shows which one. `/cancel` removes a waiting message. Outside Git, Wright uses the current directory. In a terminal, use `wright --ui tui --environment worktree` for an isolated session.

## Review before committing

Open **Changes**. The Git view includes everyone's uncommitted edits in this checkout. A partially staged file appears twice. Inspect both diffs and check **all staged changes** before committing. Discarding unstaged changes restores the index version and can delete new files.

![src/calc.py appears under both staged and unstaged changes. Only the staged portion will be committed.](assets/guides/worktrees.en.png)

**This session** compares recorded task writes with their earlier contents. If undo reports a conflict, inspect later edits before deciding what to restore. Closing keeps the worktree. Archiving can remove a clean worktree without new commits. A commit on an isolated branch still needs integration into your target branch.
