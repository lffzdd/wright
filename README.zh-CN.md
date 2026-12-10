# Wright

[![CI](https://github.com/lffzdd/wright/actions/workflows/ci.yml/badge.svg)](https://github.com/lffzdd/wright/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

[English](README.md) · 简体中文

**在终端和浏览器里工作的编程 Agent。** 把 Wright 指向一个项目、描述任务，它会读代码、改文件、
跑命令、搜索网页、调用 MCP 工具，直到把事情做完；有风险的操作会先问你。

![Wright 在 Web 控制台里修复两个 bug 并跑通测试](docs/assets/demo.gif)

<sub>使用 DeepSeek V4 Pro 的一次真实运行：它找到两个 bug，改文件和跑测试前都先请求批准，17 秒内让测试
全部通过。只有模型思考的部分加速了 2 倍。[查看 MP4](docs/assets/demo.mp4)。</sub>

## 为什么用 Wright

- **用你想用的模型。** 内置 OpenAI、Anthropic、Google、DeepSeek、智谱和通义千问；任何兼容
  OpenAI 或 Anthropic 协议的接口（OpenRouter、Ollama、公司内部网关）都能添加。会话中途可以换模型，
  也可以用 `--chatgpt-login` 走 ChatGPT 订阅。
- **一个真正的工作台，而不只是对话框。** 本地 Web 控制台把每次工具调用、改动 diff、上下文用量和
  待审批的操作并排展示。更喜欢键盘？同一个运行时也驱动终端 UI 和纯文本 CLI。
- **并行任务互不干扰。** 在 Git 项目里，每个 Web 会话都在自己的 worktree 和分支上运行，可以同时开
  几个任务，再分别检查。
- **默认安全。** 写文件、执行命令、访问网络都先询问；shell 命令在原生沙箱里运行；克隆下来的仓库里的
  设置、MCP 服务器和钩子默认不受信任。拿不准的时候，Wright 选择拒绝，而不是猜。
- **能持续运行的工作。** 可以委派给子 Agent、在后台跑长命令，也可以创建定时任务交给 headless 宿主
  执行；进程崩溃后，任务不会被悄悄重放。
- **可扩展。** 支持 MCP 服务器、Skills、生命周期钩子、长期记忆，以及对你自己文档的本地知识检索。

## 快速开始

需要 Python 3.10+ 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone git@github.com:lffzdd/wright.git
cd wright
uv tool install .
```

在 `~/.wright/.env` 里填任意一家厂商的 API Key：

```bash
DEEPSEEK_API_KEY=sk-...
```

然后在你的项目里启动：

```bash
cd /path/to/your/project
wright
```

浏览器会打开 Web 控制台。在模型选择器里选一个模型就可以开始了。不想安装的话，可以用
`uv run --directory /path/to/wright wright` 直接运行。

## 功能一览

**看清模型到底收到了什么。** 上下文面板按系统提示、工具和每一轮拆开每次请求的大小，还可以逐次查看每一次模型调用的回复、推理和工具调用。（[MP4](docs/assets/tour-context.mp4)）

![逐次查看会话里的模型请求](docs/assets/tour-context.gif)

**多个任务并行。** 每个会话可以有自己的 Git worktree 和分支，两个 Agent 改同一个项目也互不干扰。结果在"变更"里审查，直接提交。等待部分加速 5 倍。（[MP4](docs/assets/tour-parallel.mp4)）

![两个会话在各自的 worktree 里并行，然后提交其中一个](docs/assets/tour-parallel.gif)

**分叉或回退。** 可以从任意一条回复分叉出新会话，也可以修改之前的消息重新发送；Wright 会提示回退后哪些文件改动不会还原。（[MP4](docs/assets/tour-fork.mp4)）

![分叉会话并编辑之前的消息](docs/assets/tour-fork.gif)

<table>
  <tr>
    <td width="50%"><img src="docs/assets/subagents.png" alt="两个子 Agent 并行审查代码"></td>
    <td width="50%"><img src="docs/assets/ask-user.png" alt="Agent 询问该选哪种方案"></td>
  </tr>
  <tr>
    <td align="center"><sub>子 Agent 并行工作，完成后汇报</sub></td>
    <td align="center"><sub>需求不明确时，Agent 会先问你</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/schedules.png" alt="定时任务页面里的每日测试"></td>
    <td width="50%"><img src="docs/assets/memory.png" alt="记忆页面里的事实和 episode"></td>
  </tr>
  <tr>
    <td align="center"><sub>定时任务在你不在时继续工作</sub></td>
    <td align="center"><sub>记忆可以查看、搜索和编辑</sub></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/assets/web-zh.png" alt="中文界面"></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><sub>界面支持简体中文（设置 → 界面语言，或 <code>--interface-language zh-CN</code>）</sub></td>
  </tr>
</table>

## 界面

| 命令 | 效果 |
|---|---|
| `wright` | 本地 Web 控制台（只监听 `127.0.0.1`），包含会话、diff 和设置 |
| `wright --ui tui` | 全屏终端 UI（`/new`、`/resume`、`/model`、`/language`） |
| `wright --ui cli` | 纯文本 REPL |
| `wright --ui headless` | 运行定时任务的宿主，没有界面 |

常用参数：

| 参数 | 作用 |
|---|---|
| `--workspace DIR` | 要处理的项目（默认当前目录） |
| `-c`、`--resume [ID]` | 继续上一个会话，或从列表里选一个 |
| `--model MODEL` | 覆盖配置里的模型 |
| `--mode general` | 只读分析，不写文件、不执行命令 |
| `--environment worktree` | 新会话使用独立的 Git worktree |
| `--execution-mode host` | shell 命令不经过沙箱 |

完整列表见 `wright --help`。界面语言可以用 `wright --interface-language zh-CN` 切换为中文。

<table>
  <tr>
    <td width="50%"><img src="docs/assets/web-approval.png" alt="Wright 在修改文件前请求批准"></td>
    <td width="50%"><img src="docs/assets/tui.png" alt="同一个会话在终端 UI 中打开"></td>
  </tr>
  <tr>
    <td align="center"><sub>每次改文件、执行命令、访问网络都可以要求先审批</sub></td>
    <td align="center"><sub>同一个会话，在终端 UI 中恢复</sub></td>
  </tr>
</table>

## 模型与配置

设置厂商的 Key（`OPENAI_API_KEY`、`ANTHROPIC_API_KEY`、`DEEPSEEK_API_KEY` 等），模型选择器就会列出
该厂商当前可用的模型。其他接口在 **Settings → Models** 里添加。模型必须支持原生函数调用。

如果想固定默认模型，写在 `~/.wright/settings.json` 里：

```json
{
  "llm": { "model": "deepseek-v4-pro" }
}
```

设置了 `TAVILY_API_KEY` 或 `BRAVE_API_KEY` 后会启用网页搜索；`web_fetch` 和 `http_request` 始终可用。

项目自己的 `.wright/settings.json` 和 `.env` 只能选择模型、提供 API Key，其余内容一律忽略，因为克隆
下来的仓库或沙箱里的命令都能写这些文件。

更多：[模型和厂商](docs/models-and-providers.md) · [全部设置](docs/settings.md)

## 文件位置

Wright 不会把自己的状态写进你的仓库。

| 路径 | 内容 |
|---|---|
| `~/.wright/.env`、`settings.json` | API Key 和用户设置 |
| `~/.wright/projects/<id>/` | 会话、trace、定时任务 |
| `~/.wright/worktrees/<id>/<session>/` | 每个会话的 Git worktree |
| `~/.wright/memory/` | 长期记忆 |
| `~/.wright/mcp.json`、`{project}/.wright/mcp.json` | MCP 服务器 |
| `~/.wright/skills/`、`{project}/.wright/skills/` | Skills |

示例 Skills 和 `mcp.json` 模板在 [`examples/`](examples/)。项目里声明的 MCP 服务器只有加上
`--trust-project-mcp` 才会启动。

## 工作原理

![Wright 的四层结构：interfaces、application、domain、infrastructure](docs/assets/architecture.svg)

Wright 通过原生函数调用和模型交互。每一轮，模型要么直接回答，要么请求调用工具；Wright 按权限策略
检查每个调用，执行它（shell 命令在沙箱里执行），再带着原始的 call ID 把结果返回给模型。权限、并发
工具、checkpoint、记忆和调度都由运行时负责，而不是写在提示词里。

代码分为四层，依赖方向是单向的，由 CI 检查：interfaces 只依赖 application；application 面向 domain
的模型和 gateway 接口编程；infrastructure（模型客户端、工具、沙箱、存储）实现这些 gateway。

## 文档

| 主题 | 文档 |
|---|---|
| 权限、审批和沙箱 | [permissions.md](docs/permissions.md) |
| 设置和环境变量 | [settings.md](docs/settings.md) |
| 模型厂商、Key 和路由 | [models-and-providers.md](docs/models-and-providers.md) |
| Web 控制台、worktree 和界面语言 | [web-console.md](docs/web-console.md) |
| 工具调用协议 | [native-tool-calling.md](docs/native-tool-calling.md) |
| 子 Agent | [multiagent-control-plane.md](docs/multiagent-control-plane.md) |
| Agent 和 Shell 任务 | [unified-task-runtime.md](docs/unified-task-runtime.md) |
| 定时任务和重启安全 | [long-running-autonomy.md](docs/long-running-autonomy.md) |
| 长期记忆 | [memory.md](docs/memory.md) |
| Skills 和知识检索 | [skills-and-knowledge.md](docs/skills-and-knowledge.md) |
| 生命周期钩子和 trace | [lifecycle-hooks-and-traces.md](docs/lifecycle-hooks-and-traces.md) |
| Windows | [windows.md](docs/windows.md) |

## 开发

```bash
uv sync
uv run pytest -q
uv run ruff check src tests
uv run lint-imports --no-cache
uv run python scripts/smoke_agent.py
```

浏览器端到端测试会用脚本化的模型驱动真实的 Web 控制台，需要手动开启：

```bash
uv sync --group e2e
uv run playwright install chromium
WRIGHT_E2E_WEB=1 uv run pytest tests/e2e_web
```

Web 控制台的源码在 `web/`，改完后在该目录运行 `npm ci && npm run build`。分层规则和贡献说明见
[AGENTS.md](AGENTS.md)。

Wright 最早使用自定义的 JSON ReAct 循环，那个版本保留在 `legacy-json-react` 标签上，它保存的会话
也只能在那个版本里打开。详见 [native-tool-calling.md](docs/native-tool-calling.md)。

## 许可证

MIT
