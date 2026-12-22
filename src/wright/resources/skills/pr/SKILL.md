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
- `gh pr view --json number,url,state,title,baseRefName` shows whether the branch has a pull request, and whether `gh` works here. Whatever it says, also when `gh` cannot run, go on and push: a failing `gh` is not a refusal.

## 2. Get the branch ready

- Uncommitted changes: commit them only if the user asked for that, in the input or earlier. Load the `commit` skill for it. Otherwise leave them and mention them in the report.
- On the default branch, never push it. With commits to propose, create a branch first: `git switch -c <name>`, named like the project's other branches. The commits come along; leave the local default branch as it is and say so.
- Nothing to propose, no remote, or a detached HEAD: say so and stop.
- The commits to push contain something that looks like a secret: stop before pushing and say where it is, without repeating it. An uncommitted `.env` or key file is not pushed and no reason to stop; do not open or search it.

## 3. Push

`git push -u origin <branch>`, on its own, also when a pull request exists already, `gh` does not work or the remote is not on GitHub. Skip it only when the remote has every commit. Wright asks the user to approve every push. If the remote rejects it because it has other commits, stop and report: no force, no pull or rebase on your own.

## 4. Open or update

- The branch has an open pull request: the push updated it. Do not create another or rewrite its text. Give its link and say that it was updated. A merged or closed one does not count.
- Otherwise look for a template with `git ls-files -- ':(icase)*pull_request_template*'`; other searches skip the hidden `.github` folder. Keep its headings, fill them in, and tick only what is true. Without one, write what changes and why, and how it was tested. Never claim a check that you did not see pass.
- Follow the project's rules and the style of its commit messages for the title. Pass the text on standard input. Avoid `$(...)` and backticks in the command itself, which Wright may refuse; inside the quoted text they are fine:

```
gh pr create --base <base> --head <branch> --title 'Title' --body-file - <<'EOF'
Text
EOF
```

Add `--draft` when the user asks for a draft.

## 5. When it does not work

- `gh` is missing or not signed in, or the remote is not on GitHub: once the branch is pushed, give the user the title, the text and the next step: the `gh pr create` command to run, or opening the request on their Git host.
- Wright's sandbox does not see the user's sign-in for GitHub, SSH keys or global Git configuration, so `gh` can look signed out and a push can fail although both work in the user's own terminal. `echo $HOME` shows a temporary folder there. Do not tell the user to sign in again. Give them the `git push` and `gh pr create` commands to run in their terminal, or let them start a session with `--execution-mode host`.
- A command is refused: do not try another way around it. Stop and report.

## 6. Report

Give the link of the pull request, or begin with the fact that there is none, and what is missing. If you did not open it, always include the commands left to run, `git push` and `gh pr create`, complete with title and text, ready to paste.

If a command was refused, add this hint in your words: the request has to be approved in an interactive session, and in script mode (`wright -p`) nobody can approve, so a push never runs there.

Name anything left uncommitted. Answer in the user's language.
