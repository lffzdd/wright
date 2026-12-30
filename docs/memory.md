# Manage memory

[User guide](README.md) · [简体中文](zh-CN/memory.md) · [How Wright memory works](how-memory-works.md)

## Check what carries across sessions

1. Open **Memory → Remember something**. Enter *“Use orbit_42 as the customer ID in examples.”* Choose **To follow** and **This project**, and save.
2. Start a new session in that project. Ask *“Show me a JSON example of a customer with an ID and a name.”*
3. Open **View model requests** under the reply. Search the first call for `orbit_42` and inspect the system prompt. This lets you distinguish what Wright sent from what the model chose to use.

![Expanded orbit_42 fact showing the project, source and how the rule enters context](assets/guides/memory.en.png)

## Correct a rule

In **Memory → Facts**, check where each fact came from and which space it belongs to. Keep project conventions in **This project** and preferences that apply everywhere in **Global**. Edit the text, or choose **Use only when relevant** in its menu for a rule you rarely need. Changes reach the model from the next session. If there are many to follow, some are shortened to a one-line summary.

Facts taken from tool output appear under **Facts · N to review**. Confirm the ones to keep. The rest are removed after seven days.

Use **Forget** on the example when finished. This permanently removes the fact from memory. Earlier conversations, request logs and copies already sent to providers are separate. Recalled facts may reach your provider. [Tool checks](permissions.md) can miss paraphrases, so keep secrets out of memory.

## Reminders

Reminders are [schedules](schedules.md#reminders), not memories. Say *“Remind me tomorrow at 9:15 AM to check the release checklist.”*

## Types and scope

Facts record lasting information. A fact can apply globally, to one project or to a personal topic you open. What is under way is something you have not finished; it is noted and closed by itself, and you can edit or close it under **Memory → Under way**. Episodes belong to the project or topic where the work happened.

| | Global | Project | Personal topic |
|---|:---:|:---:|:---:|
| Fact | ✓ | ✓ | ✓ |
| Under way | ✓ | ✓ | ✓ |
| Episode | | ✓ | ✓ |
