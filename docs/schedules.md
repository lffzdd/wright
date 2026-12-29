# Scheduled tasks

[User guide](README.md) · [简体中文](zh-CN/schedules.md)

## Try a recurring review

1. Choose the project in the sidebar. Go to **Schedules → New schedule**. No session has to be open.
2. Enter a name, choose when it runs, such as every hour, and a prompt such as *“Read README.md and summarize any unresolved TODOs. Do not change files.”*
3. Choose **Create schedule**. Each run is a new conversation and can use billable model calls.
4. Choose **Run now** in the menu of the schedule to try it at once. **History** in the same menu shows what each run answered; **Open conversation** there opens a finished run as a session that you can read and continue (the latest 200 runs of a project are kept). Turn off the schedule switch to pause the example.

![New schedule form with a one-hour interval and a read-only review prompt](assets/guides/schedules.en.png)

## Reminders

Say *“Remind me at 3 PM to push the code.”* Wright shows a notice at that time and does nothing else, so it costs no model call and is not written into any conversation. In the Web console and the desktop app it appears at the top right, whichever project or conversation is open, and stays until you answer it: **Got it**, **Later** (in 10 minutes, in an hour, tomorrow at 9:00) or **Open its conversation**. A [paired phone](phone.md) and the desktop app also get a notification, and so does the browser when notifications are on in the settings. A terminal shows the reminders of its own project once. If no Wright was running at that time, the reminder comes when you open one and says when it was due. A repeated one that you did not answer is told again at its next time, not twice.

## Go on in the same conversation

Say *“Look every 10 minutes whether that test is done.”* Wright then goes on in this conversation, with everything said in it, after a turn that is still going. While the conversation is closed nothing runs. What came due meanwhile is made up for once when you open it. `/loop 10m what to do` sets up the same thing by hand. What repeats ends after 30 days: it runs one last time and says so. Deleting the conversation ends it too, and the console names what would stop before you confirm.

You never have to name the kind. Wright picks it from what you say and tells you what it set up. The **Schedules** page lists all three kinds. Under **Edit** you can change the time, the text and what happens.

## When it runs

An interval counts elapsed time. To run at 9:00 every morning, or on some weekdays only, choose **At a time of day**, or **Once** for a single date and time; it follows the clock of this computer. For anything else, ask Wright in a session, for example *“Every first of the month at 8:00, …”* or *“Whenever pyproject.toml changes, …”*. Test commands interactively before scheduling them. Unattended runs cannot answer approval prompts.

## Run without a browser

A schedule belongs to its project, whichever session created it. It runs while a Wright is open there: the terminal, or the Web console, which runs the schedules of every project in its list. When several Wrights are open in the same directory, one of them runs the schedules, and another takes over within seconds when it exits. On macOS and Linux, Wright [goes on in the background](background.md) for them when you close the last one. A run that came due while no Wright was running starts once when one starts. Editors and `wright -p` do not run schedules.

To use a dedicated foreground process, replace `DIR` with the project folder.

```bash
wright --ui headless --workspace DIR
```

Keep the process running. Ctrl-C stops the host. If another Wright already runs the schedules of this directory, it stands by until that one exits. To stop it from a service manager, send SIGTERM. This command does not install a system service. Schedules created by an older version keep waiting for their session: open it once, or turn the schedule off and on. If a run was interrupted, check its history and any changes on disk before retrying.
