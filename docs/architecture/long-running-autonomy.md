# Job scheduling

调度子系统按 Job Scheduling 理解，实现在 `application/scheduling`、
`domain/model/scheduling` 和 `application/tool_execution/schedule`。它没有把
Scheduler、Agent 和 Shell 合并成一个巨型状态机。SQLite 文件位于
`~/.wright/projects/<project-id>/tasks.sqlite3`。

`AutonomyStore` 仍是这份库的共享实现：job 定义、job run、命令、交互、工具执行日志
和运行历史都在同一个连接里。调度应用通过 `JobCatalog`、`JobRunLedger`、
`JobDispatch` 和 `RunExecution` 使用其中与调度有关的部分。跨定义、运行和工具日志的
写入仍是 store 方法内部的一个事务。

表名、JSON 字段、事件名、Web 路由和 CLI 参数保持原样。模型工具继续使用
`schedule_id` / `run_id`。`JobRun.to_dict()` 仍写出 `automation_id` 和
`automation_name`，供已有 Web 响应使用。

## 两层持久化模型

`JobDefinition` 是“以后何时做什么”的定义：

```text
active ──pause──► paused ──resume──► active
   │
   ├── once trigger consumed ──► completed
   └── cancel ────────────────► cancelled
```

`JobRun` 是某次具体执行。事件协议里它仍是 `kind=durable`：

```text
queued → dispatched → running → completed
   ▲          │           ├── failed
   │          │           ├── cancelled
   │          │           ├── waiting_retry ──► dispatched
   │          │           └── unknown
   └──────────┘ process stopped before Agent started: safe requeue
```

页面上的“立即运行”直接插入一条 `queued` 运行，归定义的来源会话，不改触发器、`next_run_at` 和暂停状态；
已有未结束的运行时拒绝。

创建运行时，任务库将名称、提示词、执行方式、运行配置和重试策略一并保存。修改定义只影响后续生成的运行。
已经排队、运行或等待重试的任务仍按各自的快照处理，历史记录也保留原来的内容。

任务库版本 9 为旧运行补齐快照。老库没有记录的字段只能取升级时的定义，无法还原更早的修改。
旧版会话内任务的 `waiting_retry` 没有可靠的工具执行记录，升级时按失败结束，避免重复执行。

## 到点后做什么

`JobDefinition.action` 决定到期的运行由谁处理。提醒、会话内循环和定时任务共用这一套定义、触发器和运行记录，没有第二个存储。

| action | 到期时 | 谁领取 |
|---|---|---|
| `notify` | 只显示文字，不调用模型，不写进任何会话 | 用户自己：处理之前一直算到期 |
| `here` | 在创建它的会话里接着做一轮 | 打开着这个会话的进程 |
| `new` | 新建独立会话运行，见下文 | 持有目录锁的宿主 |

- `action` 是 `create_schedule` 的必填参数，没有默认值，由模型按用户的话选择。说明里的规则：只需要知道选 `notify`；要接着前面的话选 `here`；能独立完成或拿不准选 `new`，因为 `here` 每次都带着整段对话。
- **提醒**：宿主生成到期的运行，状态停在 `queued`，直到用户处理。
  - 网页和桌面端：`GET /reminders` 读出所有已登记项目里到期未处理的（`application/workspace/reminder_api.py`），和打开着哪个项目、哪个会话无关。「知道了」把运行记为 `completed`；「晚点再说」只推后 `scheduled_for`，原定时间留在 `trigger_payload.scheduled_for`，所以能写明本来是几点的。回答带着 `told_at`：旧页面上的回答不会取消推迟后的那次。
  - 手机推送和桌面端系统通知：`announce_reminders(channel)` 把已告知的渠道记在 `trigger_payload.told`，每个渠道一次，重启后也不重复。只在终端显示过的，2 分钟内仍会发给手机，因为人可能不在电脑前。
  - 终端：订阅通知的会话每 5 秒最多检查一次（`SCHEDULE_NOTICES_DUE`），原子地领取自己项目的提醒并发布 `system.notice`（kind 为 `reminder_due`），领取即算处理。发布失败会放回。网页不算终端的观看者，不参与领取。
  - 重复的提醒没处理就到了下一次：更新同一条运行的时间并重新告知，不另加一条；用户推迟到更晚的，保留用户选的时间。
  - ACP 不启动宿主，编辑器里没有提醒。
- **在原会话接着做**：`SessionLoops`（`application/session_runtime/loops.py`）只读自己会话的定义。会话空闲时才生成运行并排入 `LOOP_DUE`，所以忙的时候不会堆积。间隔从上一轮结束时算起。会话没打开就没有人生成，再次打开时补一次。进程中断时正在进行的那次记为 `unknown`，不重跑。
- `/loop` 建立的就是 `here` + `interval` 的定义。一个会话最多 20 个，间隔至少 5 秒。
- 重复的 `here` 定义（`interval`、`cron`）从创建起 30 天到期（`ends_at`）：到期后的那次照常运行，事件里带 `last`，由 Agent 告诉用户，然后定义变为 `completed`。做法与 Claude Code 的会话内任务相同，避免忘掉的任务一直用模型。
- 删除会话，或关闭一个不保存的会话时，它的 `here` 定义随之取消；`notify` 和 `new` 不受影响。
- `here` 不算宿主的工作：不占运行名额，也不会让后台宿主为它留下。
- 权限：建立 `notify` 和 `here`、暂停、取消声明 `execution_control`，不需要确认：提醒什么也不做，会话里的每一步仍各自判断权限。建立 `new` 和其余修改声明 `persistent_write`，因为它在没人看着时自己运行。
- 旧版本的定义没有 `action`，迁移时记为 `new`，行为不变。

**旧承诺的搬迁**：早期版本把提醒存在记忆库的 `commitments` 表里。装配会话和打开定时任务页面时，`move_old_reminders` 把开放的条目搬走：有时间且还没提醒过的变成 `notify` 定义，ID 由原 ID 得出，重复执行不会多出一条；没有时间或已提醒过的变成普通事实。每条先写进记忆目录的 `reminders-before-schedules.json`（0600），新记录存好后才关闭旧条目，失败的留在原处，下次再搬。

## Scheduler 与单写者边界

Scheduler 线程检查触发条件、写 durable run、原子 claim、投递已领取的 `run_id`。它从不调用 `Agent.run`，也不修改 root transcript。

只提醒和在原会话里接着做的定义不经过它领取，见[到点后做什么](#到点后做什么)。

`ApplicationHost` 是一个执行目录的应用级 owner：拥有 `JobScheduler`、后台 worker、SQLite 连接、
独立 MCP 连接和控制面。CLI、TUI、Web runtime 在装配时创建或复用它，不借用来源聊天的
Renderer、队列或 MCP 连接。

CLI/TUI 退出时关闭当前进程的宿主。Web 的 `RuntimeManager` 按执行目录保留宿主；同目录
关闭后新建会话、恢复旧会话都复用它。每个已打开的来源 Session 保留自己的 `AutonomyStore`
视图和 `JobScheduler`，记录不会混入另一个会话。关闭会话不删除 job 定义，也不停止已接收的后台任务。

每个进程都可以有自己的 Host，但同一执行目录只有拿到 OS 文件锁的那个执行和恢复任务，其余待命，
等它退出后接手。待命的进程不会把仍在运行的 owner 当作崩溃现场恢复，见
[multi-process-sessions.md](multi-process-sessions.md#定时任务的持有者)。各来源 Scheduler 共享宿主的原子领取容量检查，合计
最多运行一个 durable run，不能靠新建会话绕过同目录并发限制。不同 worktree 使用不同 Host。

宿主接收领取结果后构造独立 Session 并提交给后台 worker。Durable session 不继承 root 的
transcript、cwd、plan、status 或 memory。完成事件由宿主线程消费并转交可选回调，不注入 root 上下文。

关闭 Host 时先停止所有来源 Scheduler，等待排队、启动中的任务和后台 worker 都退出，再释放 MCP、数据库和目录锁。
关闭来源会话不取消独立运行的排队号。宿主退出时还在等目录的任务保留为 `dispatched`，供后继宿主接手。
归档 worktree 前也必须确认无活跃任务或定义，并停止其宿主。进程重启后，持锁的宿主接管目录里的全部定义；
数据库中存在定义本身不等于有一个存活的执行宿主。

## 任务属于项目

定义记下自己的工作目录 `workspace_dir`，`session_id` 只说明由哪个会话创建。查看、修改、暂停、取消定义和
查看、取消运行都在项目范围内，任何会话都可以做。独立运行的领取、启动、计数和崩溃恢复都同时检查来源会话和
定义的执行目录。即使会话迁到了新 worktree，原有任务仍由原目录的宿主执行。`emit_event` 会通知项目里所有等待事件的来源。

持有目录锁的宿主每秒查一次 `sources_with_work()`，为这个目录里有活动定义或未完成运行的每个来源会话建立
`JobScheduler`，不管那个会话是否打开、是否还存在。Web 接口创建的定义没有来源会话，记为 `project`。

Web 控制台可能一个会话都没开。启动时，以及创建或恢复定义后，`SessionDirectory.run_schedules()` 为有工作、
还没有宿主的目录建立宿主：按新会话的方式装配一次，只留下宿主，不保存会话。之后在该目录打开的会话复用它。

旧版本的定义没有 `workspace_dir`，因为无法确定它该在哪个目录运行。原会话再次打开时补上，或在恢复定义时
记为所在项目的目录；在那之前不会自动执行。

## Headless 宿主

使用 `wright --ui headless --workspace DIR` 显式启动本地常驻宿主，它执行这个目录里的全部定义。
`--automation-session SESSION_ID` 只用于旧版本留下的、没有工作目录的定义，不恢复、
启动或借用那个聊天 Session。它不会
转到后台，也不开放端口；进程仍在前台，Ctrl-C 即关闭。没有窗口时由
[后台控制台](multi-process-sessions.md#没有终端的进程)执行所有项目的定义。
别的进程持有该目录的任务锁时，它待命并说明这一点。
数据库中有 job 定义只表示任务已持久化，不表示没有一个存活宿主时它仍在执行。

## 触发器

- `once`：`run_at`、相对的 `delay_seconds`，或 cron 表达式（只取下一次匹配）。最后一种和 Claude Code 的一次性任务相同：「周四下午两点」写成 `0 14 * * 4`，日期由程序算，因为模型换算星期几经常出错；
- `cron`：五段 cron 表达式，按宿主所在电脑的本地时间计算；春季被跳过的时刻顺延，秋季重复的一小时只触发一次
  （小时段为 `*` 时两次都触发）；错过的只补一次，合并规则同 `interval`；
- `interval`：固定秒数；上次运行仍活跃时合并 tick，不无限堆积；
- `file_change`：监控 workspace 内文件/目录的存在性、mtime 和大小；
- `web_change`：在数据库事务外探测公共 HTTP(S) 页面，比较状态、ETag、
  Last-Modified 和正文 SHA-256；拒绝私有/回环地址，限制 5 秒和 1 MB；
- `event`：匹配持久化的命名外部事件。

文件和网页变化按相邻两次快照比较。更新基线和创建运行在同一事务中完成，所以内容恢复成历史值也算一次变化。

终端可用 `/event <name> [JSON object]` 注入事件。其他本地进程也可以打开同一数据库，
使用 `AutonomyStore(...).emit_event(name, payload)`；`JobScheduler` 最迟在下一 polling tick 发现。

## 重启与副作用安全

- `dispatched` 表示宿主已领取，独立会话尚未启动。重启后回到 `queued`。
- 已请求取消的运行在接手时结束为 `cancelled`。若工具结果无法确认，仍标为 `unknown`。
- 会话内运行只由所属会话领取和恢复。已知失败且本轮没有调用工具时才可按策略重试，间隔从最终结束时算起。
  进程中断时仍在执行的会话内运行标为 `unknown`，不自动重放。
- 进程崩溃时后台线程里的 `running` 行由 `store.recover_interrupted` 按 `recovery_policy`
  处理：`manual`（默认）→ 标 `unknown` 不重放。只有没有任何已启动工具意图的
  `retry` 运行才会按 `max_retries` 和 delay 重排一次；已有 `started` 工具的运行
  无论策略如何都标为 `unknown`。
  不再沿原 transcript 恢复，运行途中也不写 checkpoint。
- 运行结束时，它的对话以 run id 为会话 id 存到项目状态目录的 `run-sessions/`（每个项目留最近 200 个），
  不进会话列表。在历史里点“打开对话”只是读它；用户接着聊、改名或开旁问时才移进 `sessions/`，成为普通会话：
  用任务名作标题，不带来源会话的授权，只带这次运行自己派出的子 Agent（`Session.as_conversation`）。
  worktree 中的运行也保存在项目的状态目录。继续对话可使用来源工作树，只有拥有它的会话能迁移或清理该工作树。
  保存失败只记日志，不改变 Run 的结果；被打断的运行没有对话可打开。
- 只有显式设置 `recovery_policy=retry`、且尚无工具执行过的失败运行才会按预算和 delay 重试。
  工具已执行但结果提交失败时，终态事务将工具日志和 Run 一并标为 `unknown`，清空成功结果，
  禁止外层调度器将其降级为普通失败再次执行。即使工具已有确认结果，也不能在缺少幂等契约时
  因后续模型失败而重跑整个任务。领取队列时同样检查工具日志，旧版本遗留的
  不安全 queued/waiting_retry 记录会被终结，不会继续执行。
- `cancel_schedule(run_id)` 对 queued/dispatched/waiting_retry 立即终止，对 running
  设置取消信号，Agent 和工具在正常协作取消边界观察它。它不改变规则的未来触发。
  `cancel_schedule(schedule_id)` 才会停止未来触发并请求取消该规则的活动运行。
  `update_schedule(paused=true)` 只暂停未来触发。

默认 `manual` 是故意的：任意 Agent prompt 可能写文件、调用网络或触发外部副作用，不能
仅凭“进程断了”就假定可安全重放。

对 durable 工具调用，SQLite 记录顺序为“意图 → started → 结果”，并在意图写入失败时
拒绝执行。若宿主在 `started` 后、结果提交前中断，恢复会把该工具和 Run 标为 `unknown`；
不会因为内部重领或恢复而再次执行 shell、写文件或远端副作用。该机制不宣称对任意外部
服务提供 exactly-once。

`command_id` 以 `session:<id>` 作用域持久化。相同 id、相同内容重放返回已有接受状态；
相同 id、不同内容被拒绝。交互回复只保存回答摘要的 SHA-256，不把可能敏感的回答复制进
命令去重记录。

交互命令连同载荷和状态一起保存。已接受但尚未开始的输入在重启后重新入队；运行中被打断
的命令记为 `unknown`，不会自动重放。这避免了重复副作用，但不是对 shell、MCP 或其他外部
操作的 exactly-once 保证。

待处理的权限审批和 ask-user 请求也按 Run 作用域记录。进程重启时它们一律按拒绝处理：
原来内存里的等待者已经不存在，迟到的回复不能让工具调用重新开始。将来如果要支持可恢复的
交互，必须新建一个明确的请求，而不是复用历史上的审批。

## 后台 Run 历史与子 Agent 追溯

自动任务的 SQLite 记录是后台 Run 状态和结果的权威事实来源；交互 Session 的 checkpoint
只负责交互会话恢复，不替代后台记录。每个 durable Run 在同一个 `tasks.sqlite3` 中写入有序的
`durable_run_history` 事实，包括用户输入、`ModelStep`、工具意图/启动/结果、子 Agent 的
绑定关系和最终完成事件。事件带稳定的 `event_id` 与幂等键，内容有界且不写入活跃线程、进程
句柄或未脱敏凭据。

子 Agent 使用父 Run 提供的窄 journal 工厂：工具执行记录保留 `run_id`、`step_id`、
`call_id`、`agent_task_id`、`parent_agent_task_id` 和来源 Session Run。来源聊天 Session
关闭后，宿主仍可用 Run ID 查询完整投影；Web 通过认证的
`GET /api/v1/runs/<run_id>` 查询，宿主停止后也可从显式打开项目的数据库读取，查询不会
重新启动任务或重新执行工具。

当前 schema 版本为 7；从旧版本打开数据库会增量创建历史表、补齐工具执行归属列并保留
provider 原始 call ID，不重写
既有运行，也不会因为迁移重新执行已完成或未知的副作用。历史缺失只表示旧记录没有该事实，
不会被推断成成功。

## 模型工具

调度规则使用 `schedule_id`：

- `create_schedule`
- `update_schedule`：只改给出的字段；`paused` 暂停或恢复未来触发，不影响已经产生的运行
- `list_schedules`：列出规则；带 `schedule_id` 时返回这条规则和它最近的运行，带 `run_id` 时返回那次运行的完整结果
- `cancel_schedule`：带 `schedule_id` 时停止未来触发，并请求取消该规则的活动运行；带 `run_id` 时只取消那一次运行

`run_id` 只指持久化的调度运行，一次调用不能同时给 `schedule_id` 和 `run_id` 来取消。

运行结果保留 `queued`、`dispatched`、`waiting_retry` 等原生状态。`unknown` 表示无法确认，不是成功完成。

创建或修改持久化调度会进入 permission `ask`，风险标识为
`persistent_automation`；bypass 模式同样询问，因为调度会在会话结束后继续运行。无人值守环境不会因此绕过既有工具权限：没有持久化 allow 规则
的写入、网络或外部工具仍然 fail-closed。

## 目标模式

`/goal` 让一个会话连续工作，状态是会话自己的一部分（`domain/model/session/goal.py`），随 checkpoint 保存，与定时任务无关。

- **谁来判断。** 每轮结束后，`application/session/goals.py` 把目标和设定目标以来的对话交给 `text_llm`，由它返回 `met`、`not_met`、`blocked` 或 `ended`。它没有工具，只认对话里出现过的证据。Agent 没有宣布完成的工具，这样它无法用自己的说法代替检查。读不懂的回答按 `not_met` 处理；检查出错时目标暂停，不会停在“进行中”。
- **怎样继续。** `GoalClock` 往会话的事件队列里放 `GOAL_DUE`，只有最新的一张票有效，所以暂停、清除和用户消息都能让旧的续跑作废。续跑是一次唤醒（`goal_continues`），排在用户消息之后。
- **后台任务。** 还有命令或子 Agent 在运行时不做判断，等它们结束；超过 30 分钟则唤醒一次，让 Agent 看看是否卡住。
- **额度和错误。** `model_error_display` 从错误正文的 `resets_at` 或 `resets_in_seconds` 读出恢复时间，目标进入 `waiting`，到时间再继续；没有恢复时间就暂停。ChatGPT 的正常响应头里没有恢复时间，只有额度用完时的错误正文才有。
- **重启。** 正在进行的目标恢复为 `paused`（`restarted`），由用户继续，避免一打开会话就开始花费；等待额度的目标保留原来的时间。
- **会话何时可以关闭。** 目标进行中时会话不会被回收。`wright -p` 在目标等待额度时结束，不会挂上几天。
