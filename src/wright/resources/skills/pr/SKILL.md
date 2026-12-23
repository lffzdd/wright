---
name: pr
description: Push the current branch and open a GitHub pull request, or update the one it has. Takes an optional hint such as the base branch, draft, or commit first.
---

Take the finished work on this branch to a pull request. The command is the go-ahead: do not stop to have the plan or the text confirmed. Never force-push, merge, or change Git configuration or remotes.

## 1. Look

Run each command on its own: plain read-only Git commands need no approval, combined ones may.

- `git status --short --branch` and `git remote -v`.
- `git rev-parse --abbrev-ref origin/HEAD` names the default branch. If that fails, it is usually `main` or `master`. The base is the default branch unless the input names another.
- `git log --oneline origin/<base>..HEAD` and `git diff origin/<base>...HEAD`: everything the pull request will contain, not only the last commit.
- In the sandbox `gh` looks signed out and `git push` cannot sign in. That is expected: the `git_push` and `create_pull_request` tools work there.

## 2. Get the branch ready

- Uncommitted changes: commit them only if the user asked for that, in the input or earlier. Load the `commit` skill for it. Otherwise leave them and mention them in the report.
- On the default branch, never push it. With commits to propose, create a branch first: `git switch -c <name>`, named like the project's other branches. The commits come along; leave the local default branch as it is and say so.
- Nothing to propose, no remote, or a detached HEAD: say so and stop.
- The commits to push contain something that looks like a secret: stop before pushing and say where it is, without repeating it. An uncommitted `.env` or key file is not pushed and no reason to stop; do not open or search it.

## 3. Push

Call `git_push`, also when a pull request exists already. Never use `git push` in the shell. Wright shows the user the address, branch and commits, and every push needs their approval. If the remote has other commits, stop and report: no force, no pull or rebase on your own. If the result says that the approval did not list every commit, call it once more. If the tools are not listed, find them with `tool_search`.

## 4. Open or update

- Look for a template with `git ls-files -- ':(icase)*pull_request_template*'`; other searches skip the hidden `.github` folder. Keep its headings, fill them in, and tick only what is true. Without one, write what changes and why, and how it was tested. Never claim a check that you did not see pass.
- Follow the project's rules and the style of its commit messages for the title. Then call `create_pull_request` with `title`, `body` and `base`, and `draft` when the user asks for one. When the branch is on a fork, name the original repository's remote in `base_remote`.
- The result says that the branch already has an open pull request: the push updated it. Give its link and say so. Do not rewrite its text.

## 5. When it does not work

- `gh` is missing or not signed in, or the remote is not on GitHub: once the branch is pushed, give the user the title, the text and the link from the result, or tell them to open the request on their Git host.
- A call is refused: do not try another way around it. Stop and report.

## 6. Report

Give the link of the pull request, or begin with the fact that there is none, and what is missing. If you did not open it, always include the title and text, ready to paste, and say whether the branch was pushed.

If a call was refused, add this hint in your words: the request has to be approved in an interactive session, and in script mode (`wright -p`) nobody can approve, so nothing is pushed or opened there.

Name anything left uncommitted. Answer in the user's language.
