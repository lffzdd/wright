---
name: commit
description: Commit finished changes in the repository's own message style. Takes an optional hint on what to include or how to word it.
---

Turn the finished work into a commit. The command is the go-ahead: do not stop to have the plan or the message confirmed. Do not push, amend, change Git configuration or skip hooks. Change files only to fix what a hook rejects. Run tests only if the project's rules ask for it before a commit.

## 1. Look

- Run `git status --short --branch`, `git diff HEAD` and `git log -8 --format=medium`, each on its own: plain read-only commands need no approval, combined ones may. Read untracked files that may belong.
- Read what the project says about commits, for instance in `AGENTS.md` or `CONTRIBUTING.md`.
- If there is nothing to commit, files are in conflict, or a merge or rebase is under way that the user did not ask you for, say so and stop.
- When the user asked for the merge and every conflict is resolved, the commit finishes it: stage the resolved files and run `git commit --no-edit`, which keeps Git's own message. Leave it open only if the user wants to look first.

## 2. Choose the files

- Files are already staged: the user chose them. Commit exactly those, as staged, unless the input says otherwise.
- Otherwise take the changes that make up the work: what this conversation or the input is about, or else the changes that belong together, with their tests and documents.
- Leave out scratch files, logs, personal notes, build output and edits that have nothing to do with the work.
- Never commit anything that looks like a secret: `.env` files, keys, tokens or passwords, also inside an otherwise good file. Do not open `.env` or key files, and never repeat a secret.
- One piece of work is one commit, with its tests and documents. If the subject would join two things with "and", and each works without the other, they are separate pieces: make one commit for each. When in doubt, make one.

## 3. Commit

- Stage by name: `git add -- path/one path/two`. Never `git add -A`, `git add .` or `git commit -a`. Check with `git diff --cached --stat`.
- Follow the language, prefix, length and trailers of the recent messages and the project's rules. Say what changed and why; add a body only when it helps. The input guides the wording.
- Pass the message on standard input. Avoid `$(...)` and backticks in the command itself, which Wright may refuse; inside the quoted text they are fine:

```
git commit -F - <<'EOF'
Subject line

Body, if any.
EOF
```

## 4. When it does not work

- A hook fails: read its output. Fix a small problem in the files you are committing, stage them again and commit again. If the fix is not clear, or the hook itself cannot run, stop and report. Never use `--no-verify`.
- `Author identity unknown`: never make up an identity or take one from the log. Leave the files staged, stop and report.
- A command is refused: do not try another way around it. Stop and report.

## 5. Report

Give the hash and subject of each commit, and name the files you left out with the reason. If nothing was committed, begin with that, say what is missing, and give the message you prepared.

If a command was refused, add this hint in your words: staging and committing have to be approved, and in script mode (`wright -p`), where nobody can approve, they need `--permission-mode bypass`.

If the author identity was unknown, add this hint in your words: Git has no name and email for this repository or the user. Give the two commands to run once, `git config --global user.name "..."` and `git config --global user.email "..."`, before `/commit` again.

Answer in the user's language.
