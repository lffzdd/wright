# Unified Task Runtime

Agent、Shell 和持久化任务共用控制入口，各后端分别管理执行状态。

## 核心结构

```text
Model
    ├── agent_task_id  → get_agent / wait_agent / cancel_agent / message_agent / merge_agent
    ├── command_id     → shell_output / shell_kill / list_commands
    └── schedule_id / run_id → schedule tools
              │
              ▼
        TaskService（内部路由，不暴露给模型）
              │
              ├── AgentTaskBackend ──► AgentControlPlane
              ├── ShellTaskBackend ──► Session.background_tasks + ProcessRegistry
              └── DurableTaskBackend ──► AutonomyStore（共享库；调度经 JobDispatch）
```

`RuntimeTask` 仍是 UI、事件和诊断用的只读投影，不是另一套状态机。模型看到的是
对象类型明确的标识：`agent_task_id`、`command_id`、`schedule_id`、`run_id`。

## 模型工具面

子 Agent 委派：

- `spawn_agent` / `wait_agent` / `message_agent` / `merge_agent` 常驻；`get_agent_tree`、`get_agent`、`cancel_agent` 延迟加载（`tools` 里只有占位），经 `tool_search` 拿到 schema 后按名称调用；参数是 `agent_task_id`

命令执行：

- `shell` 在后台启动或超时转后台时返回 `command_id`
- 命令自己结束、留下的进程还在运行时（如 `server &`），`shell` 在 1 秒后返回真实的退出码和输出，带 `left_running` 和
  `command_id`，留下的进程算后台命令。没有后台的 Agent 会停掉它们，命令仍按自己的退出码算成败；用户用 `!` 运行的命令留下的进程继续运行
- `shell_output` 读取输出；带 `timeout` 时先等待命令结束（超时不终止命令）
- `timeout` 是模型愿意等多久，最多 600 秒：`shell` 默认 20 秒，到时转后台；子 Agent 和定时任务没有后台，到时会终止命令，
  所以默认 120 秒，错误里会说明可以加长。执行器不改工具自己的 `timeout` 参数（MCP 工具可能以毫秒计）
- 等待期间用户发来能并入本回合的消息时，`shell_output`、`wait_agent`、`wait_schedule_run` 立刻返回，被等的工作继续运行；
  前台命令运行满 10 秒后转后台。没有后台的 Agent 不受影响
- 输出太长时，`shell` 和不带 `offset` 的 `shell_output` 返回开头和结尾，中间用一行注明省略的字节数；
  从 `next_offset` 起按页读取被省略的部分
- `shell_output` 带 `pattern` 时，在保存的全部输出里找匹配的行（正则，不分大小写），每行前面是它的字节偏移，
  接着可以用 `offset` 读它周围的内容。这样不用为了找一行错误而重跑命令
- 一次返回多少由 `tools.shell_output` 决定（默认 8000 字节），子 Agent 和定时任务相同；它不影响保存多少
- 每条命令最多保存 8 MB：一半是开头，一半是最新的结尾，中间没保存的部分会写明字节数。
  偏移按完整输出计算，读到没保存的部分时跳到其后
- `shell_kill` 终止命令及其进程组
- 命令结束后要做的事用 `CommandOperations.at_end` 登记，在宣布结束之前执行。转后台的命令写的文件由此记入会话改动，
  等到结束的一方（`shell_output`、`wright -p` 的结果）一定能看到；这些改动可能混有用户自己的编辑，不自动撤销；
- `list_commands`（延迟加载）默认只列当前 user turn 的后台命令，可按状态过滤；
  `include_all_turns=true` 只扩展到当前 session

用户在终端用 `/tasks`、在 Web 的概览页查看和停止后台任务（`SessionService.background_tasks` / `stop_background`，
`POST /sessions/{id}/background/{task_id}/stop`）。
用户停止的命令不唤醒 Agent：他已经知道结果，再跑一轮只是多花一次请求。Agent 随下一条消息得知是用户停的。

持久化调度见 [`long-running-autonomy.md`](long-running-autonomy.md)。

等待超时只结束这次等待。`unknown` / `outcome=unconfirmed` 表示无法确认，不是成功完成。
把别的家族的 id 传进来会在控制动作之前失败。

## 完成通知

Agent worker 和 Shell reader 仍向 REPL 投递内部 `TASK_DONE`。REPL 读取真实 owner 后，
交给模型的事件带有 `agent_task_id` 或 `command_id`，以及对应的后续工具名。

后台任务、会话内循环和钩子反馈唤醒 Agent 时，和用户消息走同一条路径（`session/dispatch.py` 的 `_run_turn`）：
占用目录、清掉上一轮留下的停止信号、可以被停止，并发布 `turn.started` 和结束事件。`turn.started` 的 `prompt` 为空，
`wake` 说明是什么唤醒的（`name` 是 `command`、`agent`、`loop`、`hook` 或 `other`，`text` 是具体哪一个）；
各界面据此显示一行原因，网页刷新后由会话记录里的 `runtime_event` 消息还原（`session_runtime/wake.py`）。
不要绕过它直接调用 `run_runtime_event`：界面只在一轮之内显示实时进展。

只有属于当前请求的任务才唤醒。每次唤醒都会新建一个接续的 Run，所以按 `root_run_id` 判断，不比较 `run_id`。
以下情况只给用户一条通知，下一轮（不管由什么开始）的第一次模型请求再把结果告诉 Agent（`EndedMeanwhile.keep`），否则它会以为任务还在跑：

- 任务属于更早的请求。
- 当前请求已经失败（例如额度用完、Key 无效）：唤醒只会把同样会失败的请求再发一次。
- 用户停止了当前请求：停下之后不该自己又开始。

任务在一轮进行中结束时，不等这一轮做完：下一次模型请求之前，Agent 从队列里取出还没读过的完成事件，
作为来源为 `background_notice` 的消息加进对话（`session/notices.py` 的 `EndedMeanwhile`）。它不开始新的一轮，界面也不显示。
队列里的事件不删除，轮到它时对话历史已说明模型读过，就不再唤醒。

后台命令随 Wright 进程结束。会话在新进程里继续时，历史里还没说明已经结束的后台命令，也在第一次模型请求前告诉 Agent 已经停止（`EndedMeanwhile` 创建时记下它们），否则它会去读、去停一个不存在的命令，或者说服务还在运行。

通知带上命令的输出（太长时保留开头和结尾）或子 Agent 的结果，并说明是否完整。只有不完整时才提示用哪个工具读其余部分，
否则模型会再查一遍已经拿到的内容。

模型已经知道的结果不再通知，否则它会多跑一轮，用一句“之前已经报告过”盖住真正的回答：

- 前台命令跑完、只因输出太长才登记 `command_id` 供翻页的，不投递 `TASK_DONE`。
- 对话里已有工具结果说明该任务结束（`terminal=true`）的，REPL 收到 `TASK_DONE` 后不唤醒 Agent。
  判断依据是对话历史，所以被取消的等待、被回退删掉的结果不算已读。

## 持久化调度

定时规则、条件触发和外部事件监听由独立 Scheduler 管理；调度定义不是一次运行，
不会伪装成当前的进程内任务。具体执行通过 `DurableTaskBackend` 接入 `TaskService`，
Agent/Shell 的执行内核没有被改写。完整状态机与恢复规则见
[`long-running-autonomy.md`](long-running-autonomy.md)。
