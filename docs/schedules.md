# Scheduled tasks

[User guide](README.md) · [简体中文](zh-CN/schedules.md)

## Try a recurring review

1. Open a session in the project. Go to **Schedules → New schedule**.
2. Enter a name, an interval such as one hour, and a prompt such as *“Read README.md and summarize any unresolved TODOs. Do not change files.”*
3. Choose **Create schedule**. Keep the session running. Each run can use billable model calls.
4. After the first interval, open **History** for the schedule in its original session. Check the result and any blocked actions. Turn off the schedule switch to pause the example.

![New schedule form with a one-hour interval and a read-only review prompt](assets/guides/schedules.en.png)

The interval counts elapsed time. A 24-hour interval does not select a particular local clock time. Test commands interactively before scheduling them. Unattended runs cannot answer approval prompts.

## Run without a browser

Saving a schedule persists its definition. A running Wright process must host it. When several Wrights are open in the same directory, one of them runs the schedules of all their sessions, and another takes over within seconds when it exits. Editors and `wright -p` do not run schedules.

To use a dedicated foreground process, replace `DIR` with the project folder and `SESSION_ID` with the session that created the schedule. To get the ID, open the session's menu in the sidebar and choose **Copy session ID**.

```bash
wright --ui headless --workspace DIR --automation-session SESSION_ID
```

Keep the process running. Ctrl-C stops the host. If another Wright already runs the schedules of this directory, it stands by until that one exits. This command does not install a system service. If a run was interrupted, check its history and any changes on disk before retrying.
