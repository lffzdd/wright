# Manage memory

[User guide](README.md) · [简体中文](zh-CN/memory.md) · [How Wright memory works](how-memory-works.md)

## Check what carries across sessions

1. Open **Memory → Remember something**. Enter *“Use orbit_42 as the customer ID in examples.”* Choose **This project**, select **Keep always on** and save.
2. Start a new session in that project. Ask *“Show me a JSON example of a customer with an ID and a name.”*
3. Open **View model requests** under the reply. Search the first call for `orbit_42` and inspect the system prompt. This lets you distinguish what Wright sent from what the model chose to use.

![Expanded orbit_42 fact showing the project, source and how the rule enters context](assets/guides/memory.en.png)

## Correct a rule

In **Memory → Facts**, check where each fact came from and which space it belongs to. Keep project conventions in **This project** and preferences that apply everywhere in **Global**. Edit the text, or choose **Only use on demand** for details you rarely need. Changes reach the model from the next session. If many facts are kept always on, some are shortened to a one-line summary.

Facts taken from tool output appear under **Facts · N to review**. Confirm the ones to keep. The rest are removed after seven days.

Use **Forget** on the example when finished. This permanently removes the fact from memory. Earlier conversations, request logs and copies already sent to providers are separate. Recalled facts may reach your provider. [Tool checks](permissions.md) can miss paraphrases, so keep secrets out of memory.

## Due reminders

Try *“Remind me tomorrow at 9:15 AM to check the release checklist.”* Wright shows a notice in one connected terminal or web session using the local time of the machine running Wright. A date without a time is due at 23:59:59. An undated commitment has no automatic alert.

Project reminders appear in that project. Open a personal topic to receive its reminders. Global reminders can appear in any project. If no matching session is online, reconnect within 14 days to catch up. Wright sends no system push notifications while closed.

Edit the item under **Memory → Commitments** or ask *“Move my release checklist reminder to Friday at 3 PM.”* A reminder leaves the commitment open. Mark it done or dismiss it to stop further alerts.

## Types and scope

Facts record lasting information. A fact can apply globally, to one project or to a personal topic you open. Episodes belong to the project where the work happened. Commitments track follow-up actions and reminders. To run a recurring task, create a [schedule](schedules.md).

| | Global | Project | Personal topic |
|---|:---:|:---:|:---:|
| Fact | ✓ | ✓ | ✓ |
| Episode | | ✓ | |
| Commitment | ✓ | ✓ | ✓ |
