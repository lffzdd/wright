# Choose what the agent can do

[User guide](README.md) · [简体中文](zh-CN/blocks.md)

Everything Wright can do takes room in every request: the descriptions of its tools, and the instructions that come with them. An agent is put together from blocks, and you can take off what you do not use. A request then holds less before you have said anything.

## Switching and arranging

Open **Presets** in the sidebar, then **Default**: new conversations use it. Every other preset is changed in the same way. The upper part shows what is on. Below it is every block: in colour when it is on, grey when it is off. Blocks that belong together are in one frame, as a group. Above the board are the total and a bar of what it is made of, kind by kind.

- Use the switch of a block below, or drag it up, to turn it on; drag it away from the upper part to turn it off. A whole group goes the same way. A switch never changes the place of a block.
- When only part of a group is on, the upper part still shows all of it, with the rest in grey. A group that is all off is not shown there.
- A block stays where you drop it, and both parts share one arrangement. Dragging within one part does not turn anything on or off. Dropped into a group, a block joins it; dragged out, it is on its own. Hold a block over another one for a moment to make a new group of the two.
- Click the name of a group in the lower part to rename or ungroup it; the upper part follows. Every preset has places and groups of its own, so changing one leaves the others alone. **Default arrangement** puts everything back in its place.
- Click a part of the bar or a block for its details: its tools and what each one costs. You can also switch it there, or choose another group.
- In the details of **MCP servers** and **Skills** you can pick which ones a preset has; **Default** always has all of them. With nothing picked it has all that are on in Settings, also those you add later.
- Single tools are switched under **Tools** in the sidebar, for every preset at once. A number is about how many tokens a tool adds to every request; **On demand** means it is loaded only when needed. Click a tool there to read what is sent to the model: **Parameters** lists them one by one, **Source** is the full JSON. The details of a block show the same, and its instructions in the prompt. A tool that is off is marked in the details of its block.
- With the keyboard or on a touch screen there is no need to drag: use the switches, and choose the group in the details.

The brick with a lock is always there: the **built-in rules**, such as that only you give it instructions, when it asks you first and how it uses its tools. They are the same for every preset; click the brick to read them. What you change is the brick beside it, **Instructions**; click it to write what the agent is for, how it works and how it answers. **Default** and the presets that come with Wright have them written already. Once you change them, **Back to the original** appears. It comes off like any other brick; what you wrote is kept for when you put it back. Permissions, the sandbox and the check that keeps secrets from leaving are not blocks and cannot be taken off.

By default everything is on. For another set, copy a preset or make a new one. In the **…** menu of **Default** you can put everything on again, or use its blocks only for this project. Named sets from an earlier version are among the presets.

A block that needs something first, such as an image model or an MCP server, shows **Set up**. A server or skill that is off in Settings is in no preset.

New conversations use what you choose here. Those that are open keep theirs.

## One conversation

In a new conversation on the web page, click the name of the preset below the message box. A small board opens in place: solid bricks are on, dashed ones are off, and a click changes them. This counts for that conversation only; the next one starts with **Default** again. **Save as preset** keeps it, and the last three you put together this way stay at the top to use again. Once a conversation has begun, click the name of the preset next to its title for the same board. It counts from your next message on.

In the terminal and in an editor, `/blocks` changes the blocks of the open conversation only, from your next message on.

Changing blocks in the middle of a conversation costs a little more once: the provider can no longer reuse what it had cached.

```text
/blocks                 show them
/blocks minimal         use a set: bare, minimal, coding or all
/blocks +web -memory    change single ones
/blocks default         follow the settings again
```

## What happens without a block

- **Instructions**: it no longer works the way you wrote, and has only the built-in rules. The text is kept.
- **Read files**: it sees only the text of short attachments. It cannot open other files, nor the rest of a long attachment.
- **Change files**: it cannot change files directly. With commands it still can.
- **Run commands**: it cannot run tests, use Git or leave a development server running.
- **Project instructions**: it does not see your own instructions, nor the `AGENTS.md` or `CLAUDE.md` of the project. An agent that does not change the project, such as one that answers letters, does well without them and costs less. The card names the files they come from.
- **Memory**: nothing is recalled or saved, also not in the background. What is already saved stays.
- **Schedules and reminders**: the agent cannot make new ones. Those that exist go on.
- **Task plan**: Plan mode brings it along anyway.

Subagents and scheduled runs start from the same blocks.

When something you ask for needs a block that is missing, the agent says which one, and a card appears in the conversation. **Add and go on** gives it to this conversation, and the agent continues. The card then becomes one line, with your answer at the right: **Added** or **Not added**. Both stay as it was decided then. When you change blocks or the preset yourself, your next message gets a line above it that says what was added and removed. Click the name of a block in the conversation to see what it holds and whether the conversation has it now. If the conversation runs as a work, you can also **Add to “name” for good**. In a trial on the workbench it always goes into the work. The terminal and editors show the `/blocks` command to type instead. Putting on a block never loosens the permissions.

## By file

```json
{ "tools": { "blocks": ["coding", "memory"] } }
```

`tools.blocks` takes the names of sets and blocks: `instructions`, `read`, `edit`, `shell`, `project`, `plan`, `git`, `memory`, `skills`, `knowledge`, `agents`, `ask`, `schedule`, `web`, `browser`, `images`, `mcp`. Reading files, changing files, commands and the project instructions come along without being named; add `bare` to go without them, such as `["bare", "read", "web"]`. The instructions come along too; add `no-instructions` to go without them. Memory and the knowledge base also need their own switch, `memory.enabled` and `knowledge.enabled`; the board turns it on for you. For one run: `WRIGHT_BLOCKS=minimal wright`.
