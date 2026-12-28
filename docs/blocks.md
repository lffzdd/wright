# Choose what the agent can do

[User guide](README.md) · [简体中文](zh-CN/blocks.md)

Everything Wright can do takes room in every request: the descriptions of its tools, and the instructions that come with them. An agent is put together from blocks, and you can take off what you do not use. A request then holds less before you have said anything.

## The board

Open **Settings → Blocks**. The board at the top holds what is on. The longer the coloured edge of a brick, the more it costs. Above the board are the total and a bar of what it is made of, kind by kind.

- Drag a card onto the board to add a block, and drag a brick off to remove it. The switch on the card does the same.
- Click a part of the bar or a brick to light up its card, and again to stop.
- Click a card to see its tools and what each one costs. You can switch the block on and off there, or a single tool.
- **Settings > Tools** lists every tool under its block, with the same switches. Click a tool to read what the model is told about it.
- With the keyboard, Enter on a brick finds its card and Delete takes it off.
- On a touch screen, use the switches.
- The order of the bricks is yours. It changes nothing else.

The brick with a lock is always there: reading, writing and editing files, commands and searching text. Your project's instructions (`AGENTS.md`) have one with a lock too, since they are in every request. Permissions, the sandbox and the check that keeps secrets from leaving are not blocks and cannot be taken off.

**Minimal** has only the bricks with a lock. **Coding** leaves out memory, the browser, schedules, the knowledge base and images. **Everything** is the default. In the **…** menu you can save the set you have under a name, or use it only for this project.

A block that needs something first, such as an image model or an MCP server, shows **Set up**. All MCP servers are one block; single servers are switched on their own page.

New conversations use what you choose here. Those that are open keep theirs.

## One conversation

The button beside the model shows how much the blocks of this conversation take. Choose another set there, or switch single blocks. It applies from your next message, and to this conversation only.

Changing blocks in the middle of a conversation costs a little more once: the provider can no longer reuse what it had cached.

In the terminal and in an editor:

```text
/blocks                 show them
/blocks minimal         use a set: minimal, coding or all
/blocks +web -memory    change single ones
/blocks default         follow the settings again
```

## What happens without a block

- **Memory**: nothing is recalled or saved, also not in the background. What is already saved stays.
- **Background commands**: a command is stopped when its time is up, and no development server can be left running.
- **Schedules and loops**: the agent cannot make new ones. Those that exist go on.
- **Task plan**: Plan mode brings it along anyway.

Subagents and scheduled runs start from the same blocks.

## By file

```json
{ "tools": { "blocks": ["coding", "memory"] } }
```

`tools.blocks` takes the names of sets and blocks: `plan`, `files`, `background`, `git`, `memory`, `skills`, `knowledge`, `agents`, `ask`, `schedule`, `web`, `browser`, `images`, `mcp`. Memory and the knowledge base also need their own switch, `memory.enabled` and `knowledge.enabled`; the board turns it on for you. For one run: `WRIGHT_BLOCKS=minimal wright`.
