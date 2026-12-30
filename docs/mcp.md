# Connect an MCP server

[User guide](README.md) · [简体中文](zh-CN/mcp.md)

MCP servers add tools to a session, and may bring resources and prompts. A local server command runs software on your computer. Review the command, arguments and accessible directories before enabling it.

## Add a server from the command line

Server instructions often give a line such as `claude mcp add …` or `codex mcp add …`. Most of these work with `wright` in front:

```bash
wright mcp add playwright npx @playwright/mcp@latest
wright mcp add --env API_KEY=... airtable -- npx -y airtable-mcp-server
wright mcp add notion https://mcp.notion.com/mcp
```

Wright saves the server in `~/.wright/mcp.json`, connects once and says how many tools it has or what is wrong. New sessions use it. With `--scope project`, the server goes into the project's `.wright/mcp.json` instead (see [Project configuration](#project-configuration)).

If the instructions show a block of JSON with `mcpServers`, paste it in quotes:

```bash
wright mcp add-json '{"mcpServers": {"github": {"url": "https://api.githubcopilot.com/mcp/"}}}'
```

| Command | What it does |
| --- | --- |
| `wright mcp list` | Shows the servers, without their credentials |
| `wright mcp check [NAME]` | Connects to one server, or to all of them, and says what is wrong |
| `wright mcp login NAME` | Signs in to a remote server in the browser |
| `wright mcp disable NAME`, `enable NAME`, `remove NAME` | Switches a server off or on, or removes it |

### Keep keys out of the file

`${NAME}` in `command`, `args`, `env`, `url` and `headers` stands for an environment variable, and `${NAME:-default}` has a default. Wright also reads `~/.wright/.env`, so a key can stay there. Use single quotes, or the shell fills in the value before Wright sees it:

```bash
wright mcp add --header 'Authorization: Bearer ${GITHUB_TOKEN}' github https://api.githubcopilot.com/mcp/
```

## Find one in the web console

Open **Settings › Plugins › Discover** and choose **MCP servers**, or click **Find servers** under **Settings › Tools › MCP**. Some common servers come first, and a search also asks the [MCP registry](https://registry.modelcontextprotocol.io). Anyone can list a server there and nobody reviews them, so check who publishes one before you add it.

Each server is marked **Remote** (Wright connects to its address; nothing runs on your computer) or **Local** (a program is started on your computer). **Add** first shows that address or command, then asks for what the server needs. Keys go to the system keychain and `mcp.json` only has `${WRIGHT_MCP_…}`; without a keychain they go to `~/.wright/.env`. Removing the server removes its keys too.

Most local servers need Node.js (`npx`), [uv](https://docs.astral.sh/uv/) (`uvx`) or Docker. For a remote one that asks you to sign in, click **Authorize** after adding it.

**Settings › Tools › MCP** also lists the servers that plugins bring. They are switched and removed with their plugin.

## Add a local server by hand

1. Click **Add manually** in **Settings → Tools → MCP**, or edit `~/.wright/mcp.json`. The [example](../examples/mcp.json) shows two independent entries. Choose one and merge it into `mcpServers`.
2. For `filesystem`, install Node.js with `npx` and replace the placeholder directory with the absolute path of a small test folder. The sample uses `npx -y`, which may download and run the package. For `echo`, provide your own server script.
3. Start a new session. Check the server status and tool count. Ask Wright to list the files in the test folder using that server. Review the tool call and compare it with the folder.

## Project configuration

A repository can bring its own servers, in `.mcp.json` at its top folder (the file other coding agents read too) or in `.wright/mcp.json`. If both have a server of the same name, `.wright/mcp.json` wins.

These servers run commands the repository chose, so Wright does not start them until you agree. When you open such a project, Wright shows what each server would run:

- **Web console:** choose **Start** or **Don't start** above the message box, or later in **Settings → Tools → MCP**.
- **Terminal:** enter `/mcp trust NAME` or `/mcp distrust NAME`; `all` stands for every one that waits. The server connects in the open session.
- **Shell:** `wright mcp trust` lists the servers that wait, `wright mcp trust NAME` or `--all` approves them. Use this before a run with `--prompt`, which cannot ask.

Wright remembers your answer for the project. If the repository changes the server's command, address or variables, Wright asks again. Servers that you add yourself with `--scope project` or in Settings are approved already.

To skip the question for one run, pass `--trust-project-mcp`. To skip it for every project, turn on **Start every project's MCP servers** in Settings. Do this only if you trust every repository you open. Servers you refused stay off either way.

An approved project server replaces a user server of the same name. Local servers from project files run in the project folder, so `"args": ["./tools/server.py"]` works wherever you start Wright. Servers in `~/.wright/mcp.json` run in the folder where you start Wright, so use absolute paths there. If a connection fails, check the program's path and your sign-in first, then try again.

## Slow servers and long calls

A session you open waits up to 5 seconds for its servers. A slower one keeps connecting, and its tools are offered from the next model request after it is ready. A `wright -p` run waits for every server. Two optional fields of an entry, both in seconds, change the limits:

```json
{
  "mcpServers": {
    "browser": {
      "command": "npx",
      "args": ["-y", "some-mcp-server"],
      "startup_timeout": 120,
      "timeout": 300
    }
  }
}
```

- `startup_timeout`: how long connecting may take (30 by default). Raise it when the first start downloads a package.
- `timeout`: how long one tool call may take (60 by default).

When a call takes too long or you stop the turn, Wright tells the server to cancel it. If a server crashes, the call in progress fails and the next one connects again. Wright does not repeat a call that may have reached the server.

## Approving tools

Wright cannot tell what an MCP tool does, so it asks the first time one is used. You can allow that one call, remember the tool, or remember every tool of the server, for this conversation, this project or all projects. In the `bypass` setting it does not ask.

You can also write rules under **Settings → Permissions**, to allow, ask or deny:

| Rule | Covers |
| --- | --- |
| `mcp__github__create_issue` | One tool |
| `mcp__github__get_*` | Tools whose name begins so |
| `mcp__github__*` or `mcp__github` | Every tool of this server |
| `mcp__*` | The tools of every server |

Deny and ask rules come before allow rules and apply in every setting.

## Resources and prompts

When a server has resources (documents, records, files), the agent gets two more tools from it: `list_resources` and `read_resource`. Ask for what you need, such as "read the release plan from the notes server". Listing, and reading an address the server itself gave, needs no approval. An address filled in from a template is approved like a tool, because it can carry other content to the server.

Prompts of a server are commands for you: type `/` to find them, as `/mcp__SERVER__PROMPT`. Write the arguments after it, in order or as `name=value`. What is left over belongs to the last one:

```text
/mcp__github__review 42 look at the error handling
```

Wright asks the server for the text and sends it as your message. `/mcp` lists the prompts and their arguments.

## Large results and files

A result of more than 60,000 characters does not go into the conversation whole. Wright saves it as a file in the session's [temporary folder](permissions.md), shows the model its beginning and end, and names the file, which the model can search and read in parts without asking you. PDF, audio and other binary content is saved the same way.

- Only your account can read the files, and other sessions have to ask first. They are deleted with the session, or after a week without use.
- One file holds up to 32 MB and one session up to 256 MB. When the space is full, the oldest results are removed.
- If a result cannot be saved, it is shortened and the result says so.

## See the state and connect again

`/mcp` in the CLI and TUI lists every server, why it is not usable and what to do. The web console shows the same in the **Context** panel.

- `/mcp off NAME` and `/mcp on NAME` turn a connected server off and on for this session.
- `/mcp reconnect NAME` connects again. Changes to `mcp.json` need a new session.
- `wright --doctor` checks the files without starting a server and names the entry and field that are wrong.

| Message | What to do |
| --- | --- |
| command not found | Install the program, or write its full path in `command`. |
| exited with code N | Read what the server printed, shown below the message. A missing key in `env` is common. |
| no answer within Ns | Connect again. If it is always slow, raise `startup_timeout`. |
| cannot reach URL | Check `url` and that the server is running. |
| needs sign-in | Sign in from **Settings → Tools → MCP**, or correct the token. |

Values that look like credentials in `env`, `headers`, `args` and `url` are replaced with `[redacted]` in errors, results and settings. The replacement goes by the field name and the shape of the value, so keep credentials in `env` or `headers` under a name such as `API_KEY`.
