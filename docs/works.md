# Presets: put together an agent of your own

[User guide](README.md) · [简体中文](zh-CN/works.md)

A preset is an agent put together from blocks, with a name, that you can use again and again. Wright comes with a few, for coding, asking, reviewing and writing, and you can make your own. They are under **Presets** in the sidebar, with the **Default** first: what new conversations use. To use one, click the name of the preset below the message box of a new conversation. You can also add and remove blocks there for once, see [One conversation](blocks.md#one-conversation). You need none of them: a new conversation starts with **Default**, and Wright decides by itself what to carry.

## Put one together

Under **Presets**, click **New preset**. This opens the workbench: build on the left, try it on the right. What you try goes by the changes at once, from the next message, saved or not. The conversation you try it in is not kept.

Nothing is saved until you click **Create** at the foot of the left side. For a preset that exists, **Discard** and **Save** appear there once you change something; ⌘S or Ctrl+S saves too. If you leave with changes, Wright asks what to do with them; a new preset you did not touch leaves nothing behind. Conversations that use the preset follow it from their next message after you save.

If you do not know where to begin, say under **What should it do?** what you want and click **Put it together**. The model of new conversations gives it a name, writes the instructions and chooses the few blocks it needs. The instructions are there to read and change, and a block says why it is on when you point at it. A block that is not set up yet is not added, and you get a button to set it up. Where it is not sure it asks. You can leave that open, answer in place, or say something under **Anything else to change?**, such as "a friendlier tone", and click **Change it**: the instructions and blocks follow, you see what changed, and **Take it back** restores what was there. Unless you ask, your changes are not touched again. If your sentence names a time, you see when it will start by itself; **Create** sets that up too, unless you switch it off. **Say it differently** goes back to your sentence. All this is only there for a new preset. Once it is created, **Start using it** opens a conversation with it.

You can also ask in a conversation, such as "make me a preset that sums up bad reviews every Friday". Wright shows a card; **Put it together** on it opens this page with the preset drafted from what you said, for you to look at and create.

- **Instructions**: who it is, how it works and how it answers, in your own words. The presets that come with Wright, and **Default**, have them written already: change what you like, and **Back to the original** undoes it. Until you change them, they are updated along with Wright. With them Wright no longer calls itself a coding assistant, and your words decide the length and tone of replies. The rules that keep you safe stay.
- **Model**: without a choice, it uses the model of new conversations.
- **Blocks**: drag one to the upper part to add it, and away from there to remove it. The switches below do the same. Click **MCP servers**, **Skills** or **Knowledge base** to pick which ones it has. The number above is what every request holds.
- **Other presets it can call on**: add other presets, and it hands them the parts that are their kind of work.
- **Ways to begin**: texts on its front page that one click puts into the message box. Without words of its own, a button shows how its text begins.
- **Starts by itself**: it begins at a set time, while Wright is open. The menu of each one runs it at once and shows how each run went.

A preset cannot loosen permissions or the sandbox. Those are the same for every preset.

## Call on one in a conversation

Type `@` in the message box, pick a preset and say what it should do, such as "have @Writing shorten this". It does that part, and the result comes back to the conversation you are in. You do not have to add it first or switch presets. Name it again and it goes on from where it was, with what it knew before; say "start a new one" to begin afresh. In the sent message its name is a chip with its icon; click it to see what the preset is and what else Wright told the model.

What you pick becomes a label with its icon in the box, and one Backspace takes it off. Files and other conversations look the same.

A preset you named stays available in that conversation. Click the name of the preset beside the title: it is in the row **Can call on**, where a click takes it off. Presets that are part of another one are in that row too, and taking one off there is for this conversation only.

`@` also finds [other conversations and files](web-console.md) of the project.

## Change it while you use it

When something is not as you want it, say so in the conversation, such as "from now on, never more than 60 words". It does so at once, and shows a card with the lines of its instructions that would change. Only **Always do it this way** changes them, for every conversation with that preset from then on. **Take it back** restores what was there. If you click nothing, nothing changes.

Something meant for once, such as "this one in English", gets no card. Who you are and what you want from every agent belongs in memory, which takes the **Memory** block. In conversations with **Default** such wishes go into memory too; its instructions are changed on the workbench.

## See whether a change made it worse

While you try an agent on the workbench, point at the end of an answer and choose **Keep as a test question**. The question is kept, and a page **Test questions** appears on the right. After you change the instructions, the model or the blocks, choose **Ask again**: every question is asked again with the agent as it is now, and the answers before and after stand side by side, each with the tokens it took. You decide which is better. **Take the new one** makes it the answer that later ones are compared with.

- Each question is asked by itself, without the conversation before it and without attachments. Up to three are asked at a time, and an agent can have 20.
- Your project stays as it is. An agent with **Change files** or **Run commands** really changes files and runs commands, in a copy of the project that is deleted afterwards. The files it changed are listed below its answer; click one to see what changed. Changes you have not committed are in the copy too, so an agent that reviews them can see them.
- When you keep a question whose answer changed files, asking it again starts from the files as they were before.
- Commands in the copy have no network. Nothing is pushed, no MCP tools or subagents are used, and whatever needs your approval is not done. What was not done is written below the answer.
- The copy has `node_modules`, but not a Python `.venv` or other files that Git ignores. List the ones you need in [`.worktreeinclude`](worktrees.md).
- In some cases there is no copy and the question only reads, which is said below the answer: the project has more than 20,000 files or 300 MB, you have hooks, or you are on Windows.
- They use as many tokens as asking in earnest. The button says about how many.
- They stay on this computer and are not part of an exported agent.

## See how it is doing

Once a preset has done something in a project, its front page lists the last few things: conversations and scheduled runs. What waits for you comes first, then scheduled runs that failed, with the reason. A run that ended but was not allowed to do something says so. Click a row to open it and go on from there; the workbench is one click away on the same page.

The number at the top right is what the preset used this month in all projects. **Settings > Usage** shows the same number for every preset under **By agent**. What a preset asks of other presets and subagents counts as its own.

## Hear when a scheduled run goes wrong

A scheduled run that failed, or was not allowed to do something, is named under **Schedules** at the top of the sidebar, which is only there while there is something new. Click it to open the run, or the cross to put it away. The name of the preset beside the title of that conversation leads to the workbench. When the same schedule goes wrong again you are not told a second time, until it has gone well in between. A run that went well is listed after those, as a new result.

Nobody is there to answer a scheduled run, so it settles small things itself and says how. When it cannot go on without something only you know, it is marked **Needs your answer**: open that conversation and answer.

With **Settings > Browser notifications** on, a notification comes too when a schedule begins to go wrong while the page is open.

### Look back at earlier runs

Beside the title of an open run is its time. The arrows go to the run before and after it, and a click on the time lists them all. Reading a run adds nothing to your conversations: it stands under its preset only while you read it. Once you write to it, rename it or open a side chat, it is a conversation like any other. The latest 200 runs of a project are kept; the ones you continued stay.

### Allow what it was refused

Nobody is there to ask during a scheduled run, so what would need your approval is refused. Open the run: above the message box is a list of what it was refused, such as a website, a folder or a command. **Allow** permits that one thing for all work in this project from then on, and **Run again** starts the schedule again. What needs your approval every time, or what a rule of yours forbids, is listed without a button. **Settings > Permissions** shows what you allowed and takes it back.

## Use several at once

A preset that cannot touch your files starts at any time. It does not wait for other conversations in the same directory, and they do not wait for it. That is every preset without the blocks **Change files**, **Run commands**, **Code tools** and **Subagents**, such as the ready-made one that answers questions. With **MCP** it depends on the servers: remote ones make no difference, while one that runs on this computer may change files, so the preset still waits.

Presets that can change files take turns in a directory, so that they do not spoil each other's work. When the first one needs an answer from you, the waiting conversation has a **Go there** button. To have them change files at the same time, give each conversation a [worktree](worktrees.md) of its own.

## Look in some documents only

Add the **Knowledge base** block and click it to choose which documents it looks in. With none chosen it looks in all of them, also those added later. If the chosen ones are removed later, it does not turn to others. You can add documents there too. See [Knowledge base](knowledge.md) for more.

## In the terminal

```text
wright --work Review --ui tui              start with a preset
wright --work Review -p "Read the diff"    run once
/work                                      see the presets and choose one
/work Review                               use it from the next message on
/work default                              go back to Wright
```

Use the name or the id. `--work` is for new conversations. `/work` also works in an editor.

## Give one to someone

**Export to a file** is in the menu at the top right of the workbench. The other person chooses **Import from a file…** under **Presets** and sees its blocks and instructions before adding it. Presets of your own that are part of it come along. The model and the choice of documents do not, because everyone has different ones.
