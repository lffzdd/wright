# Manage memory

[User guide](README.md) · [简体中文](zh-CN/memory.md) · [How Wright memory works](how-memory-works.md)

## Check what carries across sessions

1. Open **Memory → Remember something**. Enter *“Use orbit_42 as the customer ID in examples.”* Choose **This project**, select **Keep always on** and save.
2. Start a new session in that project. Ask *“Show me a JSON example of a customer with an ID and a name.”*
3. Open **View model requests** under the reply. Search the first call for `orbit_42` and inspect the system prompt. This lets you distinguish what Wright sent from what the model chose to use.

![Expanded orbit_42 fact showing the project, source and how the rule enters context](assets/guides/memory.en.png)

## Correct a rule

In **Memory → Facts**, check the source and scope. Keep project conventions in the project and personal preferences that apply everywhere in the global space. Edit the text or select on-demand recall for occasional details. A new session rebuilds the persistent context. Long lists of pinned facts may be shortened to fit.

Review facts from tool output before keeping them. Unconfirmed items expire after seven days.

Use **Forget** on the example when finished. This permanently removes the fact from memory. Earlier conversations, request logs and copies already sent to providers are separate. Recalled facts may reach your provider. [Tool checks](permissions.md) can miss paraphrases, so keep secrets out of memory.

## Types and scope

Facts record lasting information. A fact can apply globally, to one project or to a personal topic you open. Episodes belong to the project where the work happened. Commitments track follow-up actions and reminders. To run a recurring task, create a [schedule](schedules.md).

> *Figure placeholder · Three memory types across three spaces*
