# Use Wright in an editor

[User guide](README.md) · [简体中文](zh-CN/editors.md)

Editors that support the [Agent Client Protocol](https://agentclientprotocol.com) (ACP) can show Wright in their own agent panel. [Install Wright and set up a model](getting-started.md) first.

## Zed

Open **Agent Settings → External Agents → Add Agent → Add Custom Agent** and add:

```json
{
  "agent_servers": {
    "Wright": {
      "type": "custom",
      "command": "wright",
      "args": ["--ui", "acp"],
      "env": {}
    }
  }
}
```

If the editor cannot find `wright`, use the full path that `which wright` prints. Other ACP editors need the same command and arguments. Add `--model provider/model` to `args` to choose the starting model.

## What works

- Streamed answers and reasoning, tool calls with file locations and diffs, plans, and Stop.
- Approvals in the editor: once, for this conversation, or no. Closing the question refuses. Rules for a whole project are managed in the [Web console](web-console.md).
- Agent, Plan and Ask modes, the approval mode, the model and the reasoning effort. A mode chosen while Wright works holds from the next turn; change the model and the effort between turns.
- Earlier sessions of the project, images, attached files, enabled skills, and MCP servers configured in the editor.
- Type `/help` for the commands. `/tasks` shows or stops commands in the background, `/diff` shows what this session changed, `/context` shows how full the context is, and `/compact` summarizes the conversation.

Commands and edits run in Wright, with its usual [approvals and shell isolation](permissions.md). Wright reads files from disk, so save your changes first. Closing the editor stops running commands. [Scheduled tasks](schedules.md) do not run from an editor.

A session that is open in the Web console or a terminal can be opened here at the same time, and the other way round. Both show the same conversation, and either can answer an approval.

## Problems

Logs are in `~/.wright/logs/wright.log`. If no model is set up, run `wright` once and add one under **Settings → Models**.
