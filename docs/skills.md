# Skills and document search

[User guide](README.md) · [简体中文](zh-CN/skills.md)

## Teach a repeatable workflow

Create `.wright/skills/review-notes/SKILL.md` in the project with the following content.

```markdown
---
name: review-notes
description: Review release notes for missing upgrade instructions.
---

Compare release notes with the README. List missing upgrade steps and cite the files. Do not edit.
```

The name must match the directory. For all projects use `~/.wright/skills/review-notes/SKILL.md`. A project skill wins on name collisions. A skill can bring files along, such as `references/style.md` or `scripts/check.sh`, and name them in its text. Wright reads them without asking and never changes them in `~/.wright/skills`. Start a new session and ask *“Use review-notes to check our release notes.”* Check the timeline for the skill load. For more examples, see [sample skills](../examples/skills/).

Wright also uses the skills your repository keeps for other coding agents, in `.claude/skills` and `.agents/skills`, and the commands in `.claude/commands`. For the same name, the one in `.wright/skills` wins. Hooks and settings in `.claude` are not used.

## Run a skill by name

Type `/` in the web console or terminal and pick a skill, or type `/review-notes` followed by what it should work on. Wright comes with four:

- `/review` looks for bugs in your uncommitted changes, or in a branch, commit or path you name: `/review main...HEAD`. It reports findings and edits nothing.
- `/init` writes an [AGENTS.md](configuration.md) for the project, or improves the one you have. Wright asks before it writes the file. In a script, say it in words so that the write is not refused: `/init create AGENTS.md`.
- `/commit` commits your finished changes in the project's message style. It leaves out unrelated files and anything that looks like a secret, and never pushes. Add a hint if you like: `/commit ticket WID-17`. If you staged files yourself, it commits exactly those.
- `/pr` pushes the branch and opens a GitHub pull request with [`gh`](https://cli.github.com/), using the project's template. If the branch has an open pull request, it pushes the new commits there. It leaves uncommitted changes alone unless you ask: `/pr commit first, as a draft`.

Commands run in the [sandbox](permissions.md#where-commands-run), which cannot see your own Git and GitHub setup:

- If `/commit` says the author is unknown, run `git config --global user.name "Your Name"` and `git config --global user.email "you@example.com"` once. Sandboxed commands get only this name and email from your Git settings.
- `/pr` still works. Wright itself [pushes and opens the pull request](permissions.md#pushes-and-pull-requests) outside the sandbox, with your approval.

In a [script](scripting.md), `/commit` needs `--permission-mode bypass` or `auto`. So does `/pr`, unless you have saved an approval for the repository. With `auto` the reviewer has to allow it.

To change one, put your own skill of the same name in the project or in `~/.wright/skills`. To hide one, turn it off in **Settings › Tools** or on the Skills page.

## Manage skills in the browser

**Skills** in the sidebar of the web console lists every skill the project can use, those of [plugins](plugins.md) included. The switch beside a skill turns it off for this project. Click a name to read its `SKILL.md`, and edit it if it is yours. **Copy and customize** puts one of Wright's own skills in `~/.wright/skills`, where you can change it. A skill that does not load is listed with the reason, so you can repair it there. Deleting a skill removes its whole folder.

## Find a passage

Run `wright --with-rag` to enable document search for this run. Ask *“Search the knowledge base for installation instructions and cite the source file.”* By default Wright indexes `docs/` and `README.md`. Use [knowledge.paths](configuration.md) to choose files and folders within the project. Hidden directories and large or binary files may be skipped. Scanned PDFs need a text layer.
