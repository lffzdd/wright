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

The name must match the directory. For all projects use `~/.wright/skills/review-notes/SKILL.md`. A project skill wins on name collisions. Start a new session and ask *“Use review-notes to check our release notes.”* Check the timeline for the skill load. For more examples, see [sample skills](../examples/skills/).

## Find a passage

Run `wright --with-rag` to enable document search for this run. Ask *“Search the knowledge base for installation instructions and cite the source file.”* By default Wright indexes `docs/` and `README.md`. Use [knowledge.paths](configuration.md) to choose files and folders within the project. Hidden directories and large or binary files may be skipped. Scanned PDFs need a text layer.
