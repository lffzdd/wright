# 连接 MCP 服务器

[用户指南](README.md) · [English](../mcp.md)

MCP 服务器为会话提供额外工具。启动本地服务器会在电脑上执行程序，启用前请核对命令、参数和可访问目录。

## 添加本地服务器

1. 打开 **设置 → MCP 服务器**，或编辑 `~/.wright/mcp.json`。[示例](../../examples/mcp.json)里有两个独立条目，选一个合并到 `mcpServers` 下。
2. 使用 `filesystem` 时，先安装带 `npx` 的 Node.js，把目录占位符换成小型测试目录的绝对路径。示例中的 `npx -y` 可能下载并运行软件包。使用 `echo` 时需要提供自己的服务器脚本。
3. 新建会话，查看连接状态和工具数量。请 Wright 用指定服务器列出测试目录里的文件，检查调用参数，对照实际目录验证结果。

## 项目配置

默认忽略项目中的 `.wright/mcp.json`。审查文件后，用 `wright --trust-project-mcp` 启动来加载它。项目条目可以覆盖用户配置里的同名服务器。连接失败时先检查可执行文件路径和认证状态，再重试。

## 启动慢或调用久的服务器

打开会话时最多等服务器 5 秒。更慢的会继续连接，连上后从下一次模型请求开始提供工具。`wright -p` 会等所有服务器连接结束。条目里有两个可选字段可以改时限，单位都是秒：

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

- `startup_timeout`：连接最多等多久，默认 30。首次启动要下载软件包时调大。
- `timeout`：一次工具调用最多多久，默认 60。

调用超时或你停止本轮时，Wright 会通知服务器取消。服务器崩溃时，正在执行的调用失败，下一次调用会自动重连。可能已经送达服务器的调用不会自动重发。

## 查看状态和重新连接

在 CLI 和 TUI 里输入 `/mcp`，列出每个服务器的状态、不可用的原因和处理办法。网页控制台的 **上下文** 面板显示同样的内容。

- `/mcp off 名称`、`/mcp on 名称`：在本会话里关闭或打开已连接的服务器。
- `/mcp reconnect 名称`：重新连接。改了 `mcp.json` 需要新建会话。
- `wright --doctor`：不启动服务器，只检查配置文件，并指出写错的条目和字段。

| 提示 | 处理办法 |
| --- | --- |
| command not found | 安装这个程序，或在 `command` 里写完整路径。 |
| exited with code N | 看提示下面服务器打印的内容，常见原因是 `env` 里缺少 Key。 |
| no answer within Ns | 重新连接；一直很慢就调大 `startup_timeout`。 |
| cannot reach URL | 检查 `url`，确认服务器在运行。 |
| 需要登录 | 在 **设置 → MCP 服务器** 里登录，或改正 token。 |

`env`、`headers`、`args`、`url` 里看起来像凭据的值，在错误、结果和设置页里显示为 `[redacted]`。判断依据是字段名和值的形状，所以请把凭据放在 `env` 或 `headers` 里，并使用 `API_KEY` 这类名字。
