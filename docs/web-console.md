# Web console and sessions

[User guide](README.md) · [简体中文](zh-CN/web-console.md)

Run `wright` in your project. Wright opens a browser on `127.0.0.1` using a free port. With `wright --no-open`, open the printed URL yourself. It contains a one-time sign-in token. Keep it private.

## Follow a task

1. Choose **New session**, confirm the project and [working directory](worktrees.md), then send a request.
2. For a large review, try *“Ask two sub-agents to review error handling and test coverage separately. Summarize the findings without editing files.”* Inspect the individual results before acting on the summary.
3. Review [approval prompts](permissions.md) during the task. After a reply, use **View model requests** to step through calls and search for a file name or saved rule. Context estimates can differ from provider usage.
4. Open **Changes** to review files. Closing a session keeps its directory and saved progress. A history preview shows files as they exist now.

## Switch interfaces

Use `wright --ui tui --resume` for a terminal session picker or `wright --ui cli --resume SESSION_ID` for a known checkpoint. To get an ID, open the session's menu in the sidebar and choose **Copy session ID**. In the TUI, `/language zh-CN` and `/language en` change the saved interface language. Ask for replies in your preferred language separately.
