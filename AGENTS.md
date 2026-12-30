# Wright

Wright 是一个终端编程 Agent，提供 CLI、TUI、本地 Web 控制台、headless 和 ACP（编辑器接入）五种界面。
用法见 [README.md](README.md)。前端改动另见 [web/AGENTS.md](web/AGENTS.md)。

## 常用命令

```bash
uv sync                           # 安装依赖
uv run pytest -q                  # Python 测试
uv run ruff check src tests action  # Lint
uv run pytest -q tests/test_tui.py  # 只跑一个测试文件
uv run lint-imports --no-cache    # 分层检查
uv run python scripts/smoke_agent.py     # 离线运行时测试
uv run python scripts/smoke_subagent.py
```

以下测试默认跳过，改到对应部分时再跑：

```bash
WRIGHT_SANDBOX_INTEGRATION=1 uv run pytest -q tests/runtime/test_native_sandbox.py
WRIGHT_BROWSER_INTEGRATION=1 uv run --group e2e pytest -q -n 0 tests/runtime/test_browser.py  # Agent 用的浏览器
```

真实模型矩阵（要网络）：换默认模型、改工具协议、传输层或发给模型的内容（系统提示、上下文组装）后跑。
需要真实调用来验证时就直接跑，不要因为花钱而跳过或只报"未验证"。
默认通过 Wright 的 ChatGPT 登录用 `gpt-6-luna`，不要换成 DeepSeek。只有要验证 chat、messages 传输层或覆盖多家模型时才加 `--vendor siliconflow`（Key 在 `~/.wright/.env` 的 `SILICONFLOW_API_KEY`）：

```bash
uv run python scripts/live_models.py --runs 1
```

会话行为评测（同样用真实模型，约 1 分钟）：改停止、插话、排队、后台任务、唤醒、循环、回退、恢复或压缩后跑。
通过不等于没问题，也看一眼结果文件里的 `shown`（屏幕上的对话）。只为真出过的问题加场景：

```bash
uv run python scripts/session_eval.py
```

## 设计文档

改动以下部分前，先读对应文档：

- 权限、审批、沙箱、Agent 用的浏览器：[docs/architecture/permissions.md](docs/architecture/permissions.md)
- 运行时设置（settings.json、分层、环境变量覆盖）：[docs/architecture/settings.md](docs/architecture/settings.md)
- 能力积木（哪些工具和提示词会带上、占用怎么算）：[docs/architecture/blocks.md](docs/architecture/blocks.md)
- 模型厂商、Key、ChatGPT 登录、模型列表和路由：[docs/architecture/models-and-providers.md](docs/architecture/models-and-providers.md)
- 工具调用协议：[docs/architecture/native-tool-calling.md](docs/architecture/native-tool-calling.md)
- 子 Agent 和多 Agent：[docs/architecture/multiagent-control-plane.md](docs/architecture/multiagent-control-plane.md)
- Agent 和 Shell 任务的统一控制入口：[docs/architecture/unified-task-runtime.md](docs/architecture/unified-task-runtime.md)
- 预设（拼好并存下来的 Agent）和工作台：[docs/architecture/works.md](docs/architecture/works.md)
- 定时任务和调度：[docs/architecture/long-running-autonomy.md](docs/architecture/long-running-autonomy.md)
- 长期记忆和出口检查：[docs/architecture/memory.md](docs/architecture/memory.md)。接续记忆系统工作时，先看 [记忆路线图与下一步](BACKLOG.md#记忆)，并对照当前代码和工作区改动核实进度。
- Skills 和知识检索：[docs/architecture/skills-and-knowledge.md](docs/architecture/skills-and-knowledge.md)
- 生命周期钩子和 trace：[docs/architecture/lifecycle-hooks-and-traces.md](docs/architecture/lifecycle-hooks-and-traces.md)
- Web 控制台访问、会话 worktree、MCP 图片产物、界面语言：[docs/architecture/web-console.md](docs/architecture/web-console.md)
- 多个进程使用同一项目（会话拥有者、接入、接手、跨进程排队）：[docs/architecture/multi-process-sessions.md](docs/architecture/multi-process-sessions.md)
- 手机访问（转接服务器、配对、加密、通知）：[docs/architecture/phone-access.md](docs/architecture/phone-access.md)
- 桌面 app（Electron 外壳、打包）：[docs/architecture/desktop.md](docs/architecture/desktop.md)
- 编辑器接入（ACP）：[docs/architecture/acp.md](docs/architecture/acp.md)
- 版本更新和退回、从 Claude Code 和 Codex 导入：[docs/architecture/updates-and-import.md](docs/architecture/updates-and-import.md)
- Windows 兼容和文件锁：[docs/architecture/windows.md](docs/architecture/windows.md)

## 分层规则

依赖方向由 `import-linter` 在 CI 中强制检查，规则在 `pyproject.toml`。

| 层 | 职责 | 不能依赖 |
|---|---|---|
| `interfaces` | 用户输入和输出的转换 | `infrastructure` |
| `application` | 编排业务流程 | `infrastructure`、`interfaces` |
| `domain` | 模型、规则、接口 | `application`、`infrastructure`、`interfaces` |
| `infrastructure` | LLM、存储、工具的具体实现 | `application`、`interfaces` |

- `core`、`base`、`common`、`utils` 放不含业务逻辑的通用代码，各层都可以用。
- `application/composition` 是例外：它负责把接口和实现接起来，可以引用 `infrastructure`。
- `application` 的子包之间不能有运行时循环，由 `tests/test_import_graph.py` 检查。

代码放哪里：

- 换一种界面就要改的，放 `interfaces`。
- 换一家 LLM 或存储就要改的，放 `infrastructure`。
- 其余的，流程放 `application`，规则和数据模型放 `domain`。

容易混淆的子包：

- `application/session_runtime`：各层共用的事件、发布器和运行时资源；`session`：高层编排。不要把高层代码放进 `session_runtime`。
- `application/agent`：单个 Agent 的回合循环和上下文组装；`session`：会话级的队列、分发和命令。
- `application/tool_execution`：一次工具调用（分发、审批）；`command`：shell 命令的执行和输出；`execution`：执行 ID、同一目录下工作的排队、进程内共享的运行时服务。
- `domain/model` 放数据模型，`domain/policy` 放规则（权限、上下文预算、护栏），`domain/gateway` 放给 `infrastructure` 实现的接口。
- `memory` 是长期记忆（事实、没做完的事、episode）和出口检查；`knowledge` 是文档 RAG 检索。
- `infrastructure/persistence` 存会话、记忆、任务运行记录等持久状态；`storage` 存附件、产物和 skills 文件。
- `infrastructure/runtime` 是命令执行后端和沙箱；`infrastructure/tools` 是各工具的具体实现。

## 必须遵守

- **不要往 `pyproject.toml` 的 `ignore_imports` 白名单里加新条目。** 它只能变短。遇到依赖问题，改为依赖 `domain/gateway` 的接口，或把共用定义移到 `domain`。
- **不要用函数内 import 绕开循环。** 先查清依赖方向为什么不对。可选依赖（如 `fastapi`）可以延迟 import，`TYPE_CHECKING` 只用于类型标注。加载慢的第三方库（如 `openai`、`mcp`）在模块顶部用 `core/lazy_import.py` 的 `lazy_module` 声明，首次使用时才加载；`tests/test_startup_imports.py` 检查各入口没有多加载。
- **权限和沙箱的默认值不要顺手改。** `application/tool_execution` 里选择权限存储和执行后端的代码，以及 `domain/policy/permission`，改动前要先说明影响并等用户确认。失败时必须保持拒绝，不能放行。
- **不要提交或输出密钥。** API Key 只放在被 Git 忽略的 `.env` 里。非密钥配置加到 `domain/model/settings.py` 的 `SETTING_SPECS`，不要新增 `os.getenv`；新增配置项时同步更新 `docs/architecture/settings.md` 和 `.env.example`。
- **不要提交过程产物。** `docs/` 和 `docs/zh-CN/` 放中英文用户指南，`docs/architecture/` 放长期有效的设计说明，不放带基线和测试结果的实施记录。

## 代码风格

- 代码需兼容 Python 3.10，格式和规则以 `ruff` 为准。
- 注释跟随所在文件的语言和密度。

## 测试

- 已有对应子系统目录的（如 `tests/permission/`、`tests/memory/`），测试放进去；否则放在 `tests/` 根目录。
- 写测试前先看 `tests/conftest.py`、`tests/runtime_helpers.py` 和 `tests/permission_helpers.py` 里有没有现成的夹具。
- `tests/test_architecture*.py` 和 `tests/test_import_graph.py` 是架构约束，失败时改代码，不改测试。

## 完成任务前

1. 按改动范围运行上面的检查。Python 改动至少跑 `pytest`、`ruff` 和 `lint-imports`。
2. 行为改动要有测试，修 bug 时先写能复现问题的失败测试。
3. 如实汇报：说明跑了什么、结果如何、哪些没有验证。

测试失败时，先判断是测试过时还是代码有问题，不要为了通过而改断言。

## 协作方式

- 普通功能先给简短方案（目标、改动范围、完成标准），确认后再动手。不改变对外行为、不新增模块、改动集中在少数文件里的小修改，可以直接做。
- 不要做任务范围之外的重构或清理，发现问题就单独说明。
- 决定暂不做的改进、范围外发现的问题，记到根目录 [BACKLOG.md](BACKLOG.md)：写清现状、为什么没做、什么时候该做。做完就删掉对应条目。
- 同一个问题修了两轮还没好，就停下来查根因，不要继续试。
- 只有用户要求时才提交或推送。提交信息用 Conventional Commits，例如 `refactor(agent): ...`。
