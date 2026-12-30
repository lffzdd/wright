# How Wright memory works

[User guide](README.md) · [Manage memory](memory.md) · [简体中文](zh-CN/how-memory-works.md)

## What does Wright remember?

![Four things: what to follow, what is good to know, what is under way, and what was done.](assets/memory/types.svg)

- A **fact** is one of two kinds. **To follow**: how you like things done, a project rule or a correction. *“This project uses `uv` to manage dependencies.”* **For reference**: something good to know. *“The staging host is behind the VPN.”*
- Something **under way** is what you have not finished: how far it is and what is left. *“Tokyo trip: hotel booked, flights still to buy.”*
- An **episode** records one task: its goal, steps, result and the evidence that it worked. *“`pytest` failed on a missing dependency. `uv run pytest` passed.”*

## Where does each memory belong?

![Three spaces: global, project and personal topic. All hold what to follow, references and what is under way. Projects and topics also hold episodes.](assets/memory/spaces.svg)

| Space | Example | Available |
|---|---|---|
| Global | I prefer replies in Chinese. | In every project |
| Project | This repository uses `uv`. | While you work in this project |
| Personal topic | I'm learning Japanese. | After you open the topic |

Facts and what is under way can go in any space. Episodes stay in the project or topic where they happened. While a personal topic is open, what is said there stays in that topic.

| You can say | What happens |
| --- | --- |
| “Open the renovation topic.” | Opens the topic or creates it. New facts go there by default. |
| “Let's talk about renovation. What countertop color did we pick?” | Opens the renovation topic, so the answer can use what it holds. New facts go there from now on. |
| “Search memory in the renovation topic for the countertop color.” | Looks in that topic for this turn and keeps your current topic open. |
| “Save this in the travel topic. I prefer a window seat on long train trips.” | Saves the preference to travel and leaves your default destination unchanged. |
| “Let's stop talking about renovation.” or “Let's get back to the project.” | Returns to the project and stops bringing in memories from the topic. |

There are no fixed phrases to learn. Merely mentioning renovation or discussing `renovation.py` should not open the topic. If it does, tell Wright to leave it. Leaving a topic keeps earlier messages in the conversation.

A project is the folder the session started in. Changing directories in the shell doesn't change it, and every [worktree](worktrees.md) of a project shares its memory. A fix remembered from another branch may not be in yours yet, so check the files before relying on it.

An empty search in this project won’t open other repositories. To look in another project, try *“Search memory in the alpha project for the staging nickname.”* To search more broadly, try *“Search memory across all projects for the nickname Blue Whale.”* Other projects can be searched but not changed. The results remain in your conversation.

## How do I pause memory for one turn?

Start with “For this turn, don't use memory.” Wright skips global, project and personal memories. It also skips saving facts, recording a project episode and creating reminders. Your previous topic returns on the next turn. Wright won't save the skipped content later.

If you interrupt a turn to pause memory, the pause applies to subsequent requests. Earlier requests and completed actions remain intact. Conversation history stays visible and existing reminders still arrive.

## Where do memories come from?

![Memories come from what you tell Wright, your corrections on the Memory page, the work it records and lessons it infers when a failure turns into a success.](assets/memory/sources.svg)

- **You tell it.** Say *“Remember: run tests with `uv run pytest` in this project.”* or choose **Memory → Remember something**.
- **You express a lasting preference or make a decision.** Wright may save a clear preference, feedback on its work or a settled project rule even if you don’t say “remember.” Specify “only in this repository” or “just this time” when appropriate. Saving a sensitive fact, such as a health detail, requires an explicit request to remember that detail.
- **You correct it.** When a default changes, tell Wright which rule no longer applies. It can replace the fact and keep the old version in its history. If you say “It’s 180, not 182,” Wright can keep the original object and unit. If two records match, say which one and its new value together, such as “The bookcase is 180.” On the **Memory** page, you can edit a fact directly, choose when it is used or forget it.
- **It records the work.** Wright usually saves project turns that read, edit or run something as episodes. Work in a personal topic is saved in that topic. Turns that switch topics midway, look up another project’s memory or successfully forget a memory are excluded from episodes and automatic extraction.
- **It notes what you have not finished.** When something you have under way comes up, Wright notes how far it is after the conversation, moves it on when you report news and closes it when it is done. In a project it notes only what the code and git do not show. It never reminds you or starts on it by itself. For something at a set time, make a [schedule](schedules.md).
- **It learns from a conversation.** Wright can connect a proposal, your “yes” and a later “only in this repository.” It reviews up to five eligible turns together, or runs sooner when the evidence reaches about 6,000 tokens, the session is idle for two minutes or you close it. If the agent already saved part of a turn, the review only adds what it left out. It skips turns where the agent forgot a fact. Inferred project facts must cite evidence, and preferences need your own words. This review cannot replace facts you stated, confirmed or pinned.
- **It learns from work that went wrong.** When a command fails and another way works, or you correct it, Wright notes the situation, what solved it and when that applies. The lesson belongs to its episode. Open the episode under **Memory → Episodes** to read it. Forgetting the episode removes the lesson.

When you ask Wright to remember something, it briefly confirms what changed and where. For example, “I saved the 182 cm bookcase width in your renovation topic.” Within a space, Wright recognizes some common ways of restating a preference. If you’ve already saved “Reply in English by default,” saying “I prefer replies in English” keeps the original record. If you then say “Reply in Chinese only for this project,” Wright saves a separate exception. Changing that project to Japanese later leaves English as the default elsewhere. If a record is pending review, confirm it on the **Memory** page before Wright can recall it. Wright aims to keep sensitive details out of the confirmation.

A habit Wright only worked out from the work is used when relevant, stays in the project or topic where it was seen, and links back to its episode. Wright can then treat *“this command worked last time”* as a clue without confusing it with *“you asked me to always use this command.”*

## How does a memory reach the model?

![What to follow goes with every request where it applies. References, what is under way and episodes come along when they are relevant.](assets/memory/tiers.svg)

- **What to follow** goes with every request in its project or topic, and global rules go everywhere. If there are too many, the later ones are cut to one line each.
- **What is for reference** comes along only when your message is about it, or when the agent searches for it.

You can change this for a single fact on its page: keep a reference at hand every time, or use a rule only when it is relevant.

The rules are added when a session starts. Wright reuses this snapshot to keep the prompt cache effective. The next request that uses memory refreshes the snapshot after a topic switch, a replacement in this session or a deletion with **Forget** in any session or the console. Wright can search for other changes before the next refresh.

You can say “I prefer a short answer in English. Save the details for follow-up questions.” An explicit request for this reply takes priority over a project or topic preference, which takes priority over a global preference. You can still say “Explain this one in detail in French.”

Suppose you normally use Chinese and ask for English in one repository. Entering a personal topic pauses the repository’s reply preferences. Wright uses the topic’s language preference if you set one, or Chinese otherwise. Leaving the topic restores English in that repository. A one-time language request leaves your saved preferences unchanged.

Wright usually picks a few facts and earlier episodes that match what you asked. When you open a topic, Wright brings back what is under way there and what was done last. In the Web console, the page of a new session lists what is under way; pick one to go on with it. Standalone replies like “OK, continue” and “Run the tests” skip this selection. What is to be followed is still there. To draw on earlier work, try “Run the tests the way we did last time.” The agent can look up more with `memory_search` and `memory_read`. Try asking *“Which test command worked last time, and what's your evidence?”* Then open **View model requests** under the reply and search for `uv run pytest`.

If you ask about a business trip, a saved note might only mention flights and hotels. When the first selection misses the topic, Wright can try related words in the same readable spaces. If that finds new candidates, one extra model call checks them against your original question.

Wright matches words by default. If you save notes in one language and ask in another, turn on **Settings → Memory → Options → Recall by meaning too** and choose a model. Your memories and messages are then sent to that model's provider. Anything with sensitive details, such as your health, is left out, both facts and past work. If the provider can't be reached, Wright goes back to matching words.

Picking memories and learning lessons can add model calls. To use a smaller model for them or turn them off, see `llm.memory_model`, `memory.recall` and `memory.auto_extract` in [Configuration](configuration.md). Exact limits are in the [technical design (Chinese)](architecture/memory.md).

## What changes over time?

![What to follow goes along every time, or only when relevant. What you say starts with the first, inferred habits with the second. A newer fact can supersede one, and forgetting removes it for good.](assets/memory/lifecycle.svg)

- What you say to follow is there every time, and stays so until you change it.
- A habit Wright only worked out is used when relevant. Once you confirm it, two episodes support it or it has been used three times, it goes along every time. If it then goes unused for two months, it goes back.
- What Wright worked out and nobody used for half a year is removed.
- When a convention changes, a new fact can **supersede** the old one. The old version stays as history.
- Facts taken from tool output wait for your confirmation and aren't recalled until then. Unconfirmed ones are removed after seven days.
- Something under way that has not moved for 60 days is put away. You can still find it, and it opens again when it moves.
- Older episodes are compressed, so their detailed steps may not be kept.

You can undo most changes on the **Memory** page. **Forget** is permanent. Forgetting a current fact also removes its linked earlier versions in the same space, linked episodes dedicated to saving that fact and inferences based solely on those records. Wright clears their snapshots and notes from the change log. Forgetting an older version leaves newer versions intact.

Past conversations, independent work episodes, older episodes without links and copies in other spaces may still contain the same information. You can review and remove separate memory records on the **Memory** page. Forgetting cannot recall information already sent to a provider.

## What can leave the machine?

![Every fact shows its source, tool output waits in quarantine, private memories are checked before they leave, and you can review, correct or forget any memory.](assets/memory/trust.svg)

Memories are stored on your machine in `~/.wright/memory/memory.db`. Recalled memories are part of each request sent to your model provider. The memory model also sees candidate memories when it picks them or learns a lesson.

Before a tool call sends something out, such as a push, a pull request, a web search or a message, Wright checks it for private memories, then applies the usual [permissions](permissions.md). For a push it reads every commit that is not on a remote yet. Suppose Wright remembers your email address and it ended up in a project file. Wright asks you before pushing that commit, even if pushes are already approved. Files and commits that stay on your machine are not held. Credentials are blocked there as well. The check stays on when `memory.enabled` is `false`, because a resumed conversation can still contain earlier memories.

The check can miss reworded text, network calls made inside scripts and commits that you push yourself outside Wright. Review sensitive actions yourself and keep secrets out of memory.

## From one task to the next

![The loop: long-term memory is recalled into a request, each tool call is checked, the turn is recorded as an episode and a lesson can flow back. You can review and correct memory at any time.](assets/memory/overview.svg)

A request brings in the memories that matter. Every tool call is checked before it runs. An eligible project turn is saved as an episode, and a lesson from it can become a fact for next time. You can review and correct any of it on the **Memory** page.

[Try it on a real fact](memory.md) · [Review permissions](permissions.md) · [Technical design (Chinese)](architecture/memory.md)
