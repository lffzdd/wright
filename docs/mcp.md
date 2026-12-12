# Connect an MCP server

[User guide](README.md) · [简体中文](zh-CN/mcp.md)

MCP servers add tools to a session. A local server command runs software on your computer. Review the command, arguments and accessible directories before enabling it.

## Add a local server

1. Open **Settings → MCP servers** or edit `~/.wright/mcp.json`. The [example](../examples/mcp.json) shows two independent entries. Choose one and merge it into `mcpServers`.
2. For `filesystem`, install Node.js with `npx` and replace the placeholder directory with the absolute path of a small test folder. The sample uses `npx -y`, which may download and run the package. For `echo`, provide your own server script.
3. Start a new session. Check the server status and tool count. Ask Wright to list the files in the test folder using that server. Review the tool call and compare it with the folder.

## Project configuration

Wright ignores project `.wright/mcp.json` by default. After reviewing it, start with `wright --trust-project-mcp` to load it. A project entry can override a user server of the same name. If connection fails, check executable paths and authentication before retrying.
