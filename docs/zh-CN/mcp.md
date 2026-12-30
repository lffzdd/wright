# 连接 MCP 服务器

[用户指南](README.md) · [English](../mcp.md)

MCP 服务器为会话提供额外工具，还可能带有资源和提示模板。启动本地服务器会在电脑上执行程序，启用前请核对命令、参数和可访问目录。

## 在网页控制台里找

打开 **设置 › 插件 › 发现**，选 **MCP 服务器**，或在 **设置 › 工具 › MCP** 里点 **找更多**。先列出一些常用的服务器，搜索时还会查 [MCP 官方库](https://registry.modelcontextprotocol.io)。官方库里任何人都能登记，没有人工审核，添加前看清发布者。

每个服务器都标明是**远程**（连接它的网址，不在你电脑上运行程序）还是**本机运行**（在你的电脑上启动一个程序）。点 **添加** 会先列出它连接的地址或运行的命令，再填写它需要的参数。密钥存进系统钥匙串，`mcp.json` 里只写 `${WRIGHT_MCP_…}`；没有钥匙串时存进 `~/.wright/.env`。删除服务器时，它的密钥一起删掉。

本机运行的服务器大多需要先装好 Node.js（`npx`）、[uv](https://docs.astral.sh/uv/)（`uvx`）或 Docker。需要登录的远程服务器，添加后点 **认证**。

**设置 › 工具 › MCP** 里也会列出插件带来的服务器，它们随插件一起启用和移除。

## 用命令行添加

服务器的说明里常有 `claude mcp add …` 或 `codex mcp add …` 这样一行，开头换成 `wright` 大多能直接用：

```bash
wright mcp add playwright npx @playwright/mcp@latest
wright mcp add --env API_KEY=... airtable -- npx -y airtable-mcp-server
wright mcp add notion https://mcp.notion.com/mcp
```

Wright 会把服务器存进 `~/.wright/mcp.json`，连接一次，告诉你它有多少个工具，或哪里有问题。新会话会使用它。加上 `--scope project` 则存进项目的 `.wright/mcp.json`（见[项目配置](#项目配置)）。

如果说明给的是一段带 `mcpServers` 的 JSON，加上引号直接粘贴：

```bash
wright mcp add-json '{"mcpServers": {"github": {"url": "https://api.githubcopilot.com/mcp/"}}}'
```

| 命令 | 作用 |
| --- | --- |
| `wright mcp list` | 列出服务器，不显示凭据 |
| `wright mcp check [名称]` | 连接一个或全部服务器，并说明问题 |
| `wright mcp login 名称` | 在浏览器里登录远程服务器 |
| `wright mcp disable 名称`、`enable 名称`、`remove 名称` | 关闭、启用或移除服务器 |

### 不把密钥写进文件

`command`、`args`、`env`、`url` 和 `headers` 里的 `${NAME}` 代表环境变量，`${NAME:-默认值}` 可以给出默认值。Wright 也会读 `~/.wright/.env`，密钥可以放在那里。命令里要用单引号，否则 shell 会先把值填进去：

```bash
wright mcp add --header 'Authorization: Bearer ${GITHUB_TOKEN}' github https://api.githubcopilot.com/mcp/
```

## 手动添加本地服务器

1. 在 **设置 → 工具 → MCP** 里点 **手动添加**，或编辑 `~/.wright/mcp.json`。[示例](../../examples/mcp.json)里有两个独立条目，选一个合并到 `mcpServers` 下。
2. 使用 `filesystem` 时，先安装带 `npx` 的 Node.js，把目录占位符换成小型测试目录的绝对路径。示例中的 `npx -y` 可能下载并运行软件包。使用 `echo` 时需要提供自己的服务器脚本。
3. 新建会话，查看连接状态和工具数量。请 Wright 用指定服务器列出测试目录里的文件，检查调用参数，对照实际目录验证结果。

## 项目配置

仓库可以自带服务器，写在根目录的 `.mcp.json`（其他编程 Agent 也读这个文件）或 `.wright/mcp.json` 里。两处有同名服务器时，以 `.wright/mcp.json` 为准。

这些服务器运行的是仓库指定的命令，所以要你同意后才会启动。打开这样的项目时，Wright 会列出每个服务器要运行什么：

- **网页控制台**：在输入框上方选“启动”或“不启动”，也可以之后在 **设置 → 工具 → MCP** 里选。
- **终端界面**：输入 `/mcp trust 名称` 或 `/mcp distrust 名称`，`all` 代表所有等待批准的。服务器会在当前会话里直接连上。
- **命令行**：`wright mcp trust` 列出等待批准的服务器，`wright mcp trust 名称` 或 `--all` 批准。用 `--prompt` 运行时无法询问，请先用这个命令批准。

Wright 会为这个项目记住你的选择。仓库改动了服务器的命令、地址或变量后，会重新询问。你自己用 `--scope project` 或在设置里添加的服务器不用再批准。

只想在一次运行里跳过询问，加上 `--trust-project-mcp`。想对所有项目都跳过，在设置里打开“启动所有项目自带的 MCP 服务器”；只有信任你打开的所有仓库时才这样做。你拒绝过的服务器仍然不会启动。

批准后的项目服务器会替代用户配置里的同名服务器。项目文件里的本地服务器在项目目录里运行，所以 `"args": ["./tools/server.py"]` 与从哪里启动 Wright 无关。`~/.wright/mcp.json` 里的服务器在启动 Wright 的目录里运行，请写绝对路径。连接失败时先检查可执行文件路径和登录状态，再重试。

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

## 批准工具

Wright 不知道 MCP 工具会做什么，所以第一次使用时会询问。你可以只允许这一次，也可以记住这个工具，或记住这个服务器的所有工具；期限可选本会话、本项目或所有项目。在 `bypass` 档位下不询问。

也可以在 **设置 → 权限** 里自己写规则，允许、询问或拒绝都行：

| 规则 | 覆盖 |
| --- | --- |
| `mcp__github__create_issue` | 一个工具 |
| `mcp__github__get_*` | 名字以此开头的工具 |
| `mcp__github__*` 或 `mcp__github` | 这个服务器的所有工具 |
| `mcp__*` | 所有服务器的工具 |

拒绝和询问规则优先于允许规则，在每一档下都生效。

## 资源和提示模板

服务器带有资源（文档、记录、文件）时，Agent 会从它那里多得到两个工具：`list_resources` 和 `read_resource`。直接说你要什么即可，例如“从 notes 服务器读一下发布计划”。列出资源、读取服务器自己给出的地址不需要批准。按模板填写的地址可能把别的内容带给服务器，所以和工具一样需要批准。

提示模板是给你用的命令：输入 `/` 就能找到，形式是 `/mcp__服务器__名称`。参数写在后面，按顺序写或写成 `名称=值`，多出来的内容都归最后一个参数：

```text
/mcp__github__review 42 重点看错误处理
```

Wright 向服务器取回文字，作为你的消息发送。`/mcp` 会列出各个模板和参数。

## 很长的结果和文件

超过 60000 字符的结果不会整段放进对话。Wright 把它存成文件，放在本会话的[临时文件夹](permissions.md)里，给模型看开头和结尾，并写明文件位置。模型可以搜索和分段读取这个文件，不需要你批准。PDF、音频等二进制内容也这样保存。

- 只有你的账户能读这些文件，别的会话要先询问。删除会话时一起删除，一周没有使用也会清理。
- 单个文件最多 32 MB，一个会话最多 256 MB。空间用完时先删最早的结果。
- 保存失败时结果会被截短，并在结果里说明。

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
| 需要登录 | 在 **设置 → 工具 → MCP** 里登录，或改正 token。 |

`env`、`headers`、`args`、`url` 里看起来像凭据的值，在错误、结果和设置页里显示为 `[redacted]`。判断依据是字段名和值的形状，所以请把凭据放在 `env` 或 `headers` 里，并使用 `API_KEY` 这类名字。
