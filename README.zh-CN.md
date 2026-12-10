# Wright

[![CI](https://github.com/lffzdd/wright/actions/workflows/ci.yml/badge.svg)](https://github.com/lffzdd/wright/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

[English](README.md) · 简体中文

**一个记得住、也把过程摊开给你看的开源编程 Agent。** Wright 在本地 Web 控制台或终端里读代码、
改文件、跑命令。你告诉它的事跨会话都记得，支持任何有函数调用能力的模型，发给模型的每一次请求都能查看。

![Wright 在 Web 控制台里修复两个 bug 并跑通测试](docs/assets/demo.gif)

<sub>DeepSeek V4 Pro 真实运行：用时 17 秒，花费 $0.006。[MP4](docs/assets/demo.mp4)</sub>

> **状态：** 早期，正在快速开发中，版本之间可能有不兼容的改动。

## 为什么用 Wright

- **可审查的记忆。** 偏好和项目规则在会话之间延续。每条记忆都标明是你说的还是 Agent 推断的；从工具输出里
  得到的先放进隔离区，等你确认；个人信息要写进文件、命令或网络请求前，必须经过你批准。
- **任何模型，成本低。** 内置 OpenAI、Anthropic、Google、DeepSeek、智谱和通义千问；任何兼容
  OpenAI 或 Anthropic 协议的接口都能添加，也可以用 `--chatgpt-login` 登录 ChatGPT 套餐。
- **没有黑箱。** 逐次查看每一次模型请求：系统提示、工具、历史、回复和 token 数。
- **会话并行。** 每个 Web 会话可以有自己的 Git worktree 和分支，在“变更”面板里审查和提交。
- **默认安全。** 改文件、跑命令、访问网络都先问你，Shell 命令在沙箱里运行，克隆下来的仓库自带的设置、MCP 服务器和钩子不会被信任。

此外还有：子 Agent、后台命令、定时任务、MCP、Skills、钩子，以及对你自己文档的检索。

## 快速开始

需要 Python 3.10+ 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone https://github.com/lffzdd/wright.git
cd wright
uv tool install .
```

在你的项目里运行 `wright`。在打开的 Web 控制台里进入 **设置 → 模型**，粘贴 API Key，选一个模型。

## 功能一览

**跨会话的记忆**，个人信息不会混进你的代码。（[MP4](docs/assets/tour-memory.mp4)）

![记住项目规则和邮箱，在新会话里自动用上规则，并拦下把邮箱写进文件](docs/assets/tour-memory.gif)

**查看每一次模型调用。**（[MP4](docs/assets/tour-context.mp4)）

![逐次查看会话里的模型请求](docs/assets/tour-context.gif)

**任务并行**，各自在独立的 worktree 里。（[MP4](docs/assets/tour-parallel.mp4)）

![两个会话在各自的 worktree 里并行，然后提交其中一个](docs/assets/tour-parallel.gif)

**从任意消息分叉或回退。**（[MP4](docs/assets/tour-fork.mp4)）

![分叉会话并编辑之前的消息](docs/assets/tour-fork.gif)

<table>
  <tr>
    <td width="50%"><img src="docs/assets/web-approval.png" alt="改文件前请求批准"></td>
    <td width="50%"><img src="docs/assets/subagents.png" alt="两个子 Agent 并行审查代码"></td>
  </tr>
  <tr>
    <td align="center"><sub>改文件、跑命令、访问网络前先批准</sub></td>
    <td align="center"><sub>子 Agent 并行工作</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/schedules.png" alt="定时任务页面里的每日测试"></td>
    <td width="50%"><img src="docs/assets/tui.png" alt="同一个会话在终端界面里"></td>
  </tr>
  <tr>
    <td align="center"><sub>定时任务</sub></td>
    <td align="center"><sub>同一个会话在终端界面里</sub></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/assets/web-zh.png" alt="中文界面"></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><sub>支持中文界面：设置 → 界面语言，或 <code>--interface-language zh-CN</code></sub></td>
  </tr>
</table>

## 记忆如何工作

![三种记忆（事实、经历、承诺）分布在三个空间（全局、项目、个人话题），每条都标明来源](docs/assets/memory.zh-CN.svg)

Wright 有三种记忆：**事实**（什么是对的）、**经历**（某个回合里发生了什么）和**承诺**（答应要做或要提醒你的事）。
每条记忆都属于一个空间：**全局**放关于你的事，**项目**放这个仓库的事，**个人话题**是你主动开的。经历总是属于项目。

- **每条都知道自己从哪来。** 是你说的、Agent 推断的，还是工具返回的，由规则判定，不由模型决定。来自工具的事实
  先进隔离区，等你确认；凭据永远不会被记下。
- **召回有预算。** 置顶和索引的事实组成常驻块，每个会话只生成一次，不破坏提示缓存；每一轮再补最多 5 条事实和
  3 条过往经历。
- **隐私不外泄。** 记忆里的个人信息要写进文件、命令或网络请求前，必须经过你同意。
- **会自己整理。** 事实按使用情况升级或降级，旧经历会被压缩，每次改动都能撤销；遗忘就是真删。

完整设计见 [docs/memory.md](docs/memory.md)。

## 用法

| 命令 | 界面 |
|---|---|
| `wright` | `127.0.0.1` 上的 Web 控制台 |
| `wright --ui tui` | 终端界面 |
| `wright --ui cli` | 纯文本 REPL |
| `wright --ui headless` | 只运行定时任务，没有界面 |

常用参数：`--workspace DIR`、`-c` / `--resume [ID]`、`--model MODEL`、`--environment worktree`。
完整列表见 `wright --help`。

## 配置

所有配置都在 **设置** 里：厂商和 Key、默认模型、网页搜索、MCP 服务器和权限。厂商 Key 也可以用
环境变量提供，例如 `DEEPSEEK_API_KEY`。

Wright 的状态都放在 `~/.wright` 下，不会写进你的仓库：

| 路径 | 内容 |
|---|---|
| `~/.wright/.env`、`settings.json` | Key 和设置 |
| `~/.wright/projects/<id>/` | 会话、trace、定时任务 |
| `~/.wright/worktrees/<id>/<session>/` | 会话 worktree |
| `~/.wright/mcp.json`、`skills/` | MCP 服务器和 Skills（项目里的 `.wright/` 也可以放） |

示例在 [`examples/`](examples/)。详见 [设置](docs/settings.md) 和 [模型与厂商](docs/models-and-providers.md)。

## 开发

```bash
uv sync
uv run pytest -q
uv run ruff check src tests
uv run lint-imports --no-cache
```

浏览器端到端测试（默认不跑）：

```bash
uv sync --group e2e && uv run playwright install chromium
WRIGHT_E2E_WEB=1 uv run pytest tests/e2e_web
```

Web 控制台源码在 `web/`（`npm ci && npm run build`）。贡献说明见 [AGENTS.md](AGENTS.md)。

## 许可证

MIT
