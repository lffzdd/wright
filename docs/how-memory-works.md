# How Wright memory works

[User guide](README.md) · [Manage memory](memory.md) · [简体中文](zh-CN/how-memory-works.md)

## What does Wright remember?

Imagine you're preparing a release. One convention will matter again, a test result describes what happened today, and a follow-up belongs on tomorrow's list.

- A **fact** records a preference, convention or correction. For example, *“This project uses `uv` to manage dependencies.”* Pin it to give it priority in future sessions.
- An **episode** records a task's goal, actions, outcome and verification evidence. For example, *“Running `pytest` failed on a missing dependency. The tests passed with `uv run pytest`.”* A completed task alone tells you nothing about whether tests passed.
- A **commitment** tracks a promise such as *“Remind me to document the test setup before release.”* Open commitments with a due date can appear in session context starting seven days before they are due. For automatic execution, use [scheduled tasks](schedules.md).

## Where does each memory belong?

| Space | Example | When available |
|---|---|---|
| Global | I prefer replies in Chinese. | Across projects |
| Project | This repository uses `uv`. | While working on this project |
| Personal topic | I'm learning Japanese. | After opening the Japanese study topic |

Facts and commitments can belong to any of these spaces. Episodes stay with their original project. Opening a personal topic makes it the default destination for new facts. An explicit memory search can target other spaces.

> *Figure placeholder · Three memory types across three spaces*

The session's project root determines which project memories are available. Changing directories in a shell keeps the same space. Different [worktrees](worktrees.md) of a project share it. A fix from another branch may still be missing in yours. Check the files and run the relevant tests.

## How can a past attempt help next time?

You can say *“Remember to run tests with `uv run pytest` in this project.”* You can also save or correct the convention in **Memory**. Wright records the source so you can review it later.

Even without an explicit rule, Wright may extract a lesson from the earlier test failure. When automatic extraction is on, a lasting instruction or a failure followed by success in the same turn can trigger extraction. The model must cite evidence from that turn. Its own claims alone are insufficient. Preferences and feedback require user statements.

Accepted inferences start in the project's on-demand tier with a link to the original episode. A later session can use *“This command worked last time”* as a clue while keeping it distinct from *“The user asked me to run this command every time.”*

## How does a memory reach the model?

Facts have three tiers. **Pinned** facts get priority for full text, **indexed** facts have a short summary, and **archived** facts remain available for relevant tasks or explicit searches.

**At session start**, Wright builds a stable block in the system prompt. Pinned facts get about 1,200 tokens and index entries about 800. Overflowing pinned facts can be shortened to index entries. The block also includes due commitments. Keeping it stable helps prompt caching. Changing readable spaces rebuilds it. Editing a fact normally leaves the block unchanged until a new session.

**For each turn**, BM25 ranks candidates by keyword relevance. Wright can consider up to 60 facts and 40 matching episodes from earlier sessions, plus up to 10 recent episodes on the first turn. A model selects up to five facts and three episodes from the candidate IDs. The selection is reused across calls in the turn. If selection fails, the stable block remains available.

> *Figure placeholder · From candidates to the current turn*

**On demand**, the agent can use `memory_search` and `memory_read` to look up a record and its evidence. Try asking *“Which test command worked last time, and what evidence do you have?”* To check what was actually sent, open **View model requests** under the reply and search for `uv run pytest`.

### Cost and controls

Selection, extraction and some privacy checks can add model calls. The memory model defaults to the main model. In [user settings](configuration.md), use `llm.memory_model` to choose another one. Set `memory.recall` or `memory.auto_extract` to `false` to disable those steps independently.

## What changes over time?

| Source | How Wright handles the fact |
|---|---|
| You | Usually indexed. You can correct or pin it in **Memory**. |
| Automatic extraction | Starts on demand. Two supporting episodes or three uses can move it into the index. |
| Unconfirmed external content | Excluded from recall. Housekeeping removes it after seven days without confirmation. |

Inactive indexed facts can return to on-demand recall without changing their source. Older episodes may lose detailed traces during compression.

> *Figure placeholder · Confirmation, promotion, demotion, replacement and forgetting*

When a convention changes, a new fact can supersede the old one while retaining the link between versions. Most changes can be undone. **Forget** is irreversible. It permanently removes the record, clears its change snapshots and removes inferences supported only by it. Mentions in earlier chats, other episodes and provider records can remain.

## What can leave the machine?

Wright stores memories locally in `~/.wright/memory/memory.db` by default. Model requests can include recalled information. A configured memory model can also receive candidate text or evidence for selection and extraction.

Wright checks tool arguments for protected information before applying ordinary tool permissions. Suppose Wright remembers your private email address and proposes adding it to a project file. If the check matches, Wright can ask for one-time approval even if the file is already writable. Detected credentials are blocked on checked outputs. The check still runs when `memory.enabled` is off because restored conversations may contain earlier memories.

These checks cover particular tool arguments. They can miss paraphrases, writes outside the project and network activity inside scripts. Review sensitive actions and keep secrets out of memory.

## From one task to the next

Back to the release example. Wright records the test result and may extract a project-specific lesson. A later request can bring that lesson into context. Running the command still goes through the applicable tool checks and approvals. The new test result can become evidence in another episode.

> *Figure placeholder · Memory architecture, task feedback and tool checks*

[Try the memory walkthrough](memory.md) · [Review permissions](permissions.md) · [Technical design (Chinese)](architecture/memory.md)
