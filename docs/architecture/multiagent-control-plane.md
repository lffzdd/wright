# Multi-Agent 控制面

控制面跟踪父子关系、运行状态、共享预算、取消与恢复。
`AgentControlPlane` 是这些状态的唯一真值来源；`subagent.py` 只负责
把真正的 Agent 执行接到控制面上。

## 结构

```text
Root Session
└── AgentControlPlane（全树共享）
    ├── AgentTask a0001...（depth 1）
    │   └── AgentTask a0002...（depth 2）
    └── AgentTask a0003...（depth 1）

每个 AgentTask
├── 稳定 task_id / parent_id / tool_call_id
├── root_turn_id / depth / child_session_id
├── lifecycle timestamps + status
├── step reservation + actual steps
├── token usage
└── bounded result / error
```

Root 和所有后代共享同一个控制面，但每个子 Agent 仍拥有独立 `Session` 和消息
历史。控制面另存一份子 Agent 的过程记录（消息、工具调用、回合，见“过程记录”），
只给人看，不会进入任何 Agent 的上下文，因此不破坏上下文隔离。

## 生命周期

```text
begin_task
    ↓
running ──成功──→ completed
    ├────失败──→ failed
    ├────取消──→ cancelled
    └────超时──→ timed_out
```

并发容量不足时采用 fail-fast，而不是等待 semaphore。原因是运行中的父 Agent 可能都
在等待自己的孩子；阻塞等待新槽位会形成“父占槽、子等槽”的树形死锁。

## 共享预算

### Step

创建任务时先从当前 `root_turn_id` 的共享池预留 step。并发兄弟无法分别看到同一份
“剩余预算”，所以总量不会超卖。任务结束后按实际 `steps_used` 结算，未使用的预留量
可供后续任务使用。

步数是防止死循环的保险，不是工作量限额：每个子 Agent 200 步，每个用户回合共 2000 步，后者要够所有并发子 Agent
各拿满额。平时起作用的是 token 预算、运行时限和用户停止。会话快照里存过更低的回合上限时，恢复后按当前默认值。
主 Agent 每个回合的上限是 500 步，旧会话里存的旧默认值 50 恢复时同样改成 500。

### Token

每个子 Agent 的真实 `UsageEvent` 会立即累计进控制面。预算只计新消耗的 token：
每一步都会把对话重新发一遍，命中缓存读取的部分（`cache_read_tokens`）不计入，
否则只读的长任务几步就会把预算耗光。当全树达到 token 上限时，
当前 root turn 的所有运行任务都会收到取消信号。单次 LLM 请求可能略微越过边界，
因为服务端只有在请求完成后才返回准确 usage；下一项工具副作用或下一轮 LLM 调用不会
再开始。

## 取消与超时

- 子 Agent 没有正常给出答案就停下（取消、超时、失败）时，`result` 里放它已经做过的事：
  它说过的话、调用过的工具和结果摘要，父 Agent 不用从头再做。
- 控制面对父任务发出的取消会递归设置所有后代的 cancellation event。
- `ToolRuntime` 同时观察 executor deadline、父 Agent 取消和控制面取消。
- `spawn_agent` 使用独立的 30 分钟 deadline，不复用普通工具的 30 秒期限。子 Agent 等用户审批的时间也算在内。
- Python 线程不能安全强杀，因此取消是协作式的：Agent 会在每轮开始、usage 入账后、
  工具调用前检查；长工具应通过 `ToolRuntime.raise_if_cancelled()` 定期检查。
- 子 Agent 禁止启动或自动遗留后台 shell。否则子 Session 结束后父 Agent 无法管理进程。
- 用户可以在 Web 上单独停止一个子 Agent（`POST /sessions/{id}/agents/{task_id}/cancel`），
  效果等同 `cancel_agent`：取消它和它的后代，父 Agent 收到 cancelled 结果后继续。
- 子 Agent 正在等的审批或提问会随取消撤回：等待时也观察取消，撤回的审批按拒绝处理
  （不放行），工具结果写“cancelled before it was approved”，不写成用户拒绝，免得父 Agent
  误以为是权限问题。

## 过程记录

- 子 Agent 运行时，控制面持有它的 live `Session`；结束时换成一份副本
  （`DelegatedTranscript`：消息、工具调用、回合）。
- Checkpoint 把它们存在 `agent_transcripts` 下，按 `agent_task_id` 索引；恢复时仍在运行的
  工具调用标成 failed。只保留最近 `TRANSCRIPTS_KEPT`（32）个已结束子 Agent 的记录，
  运行中的不删；更早的只剩控制面摘要和回答。
- `GET /sessions/{id}/agents/{task_id}/timeline` 返回这个子 Agent 的时间线和它的模型请求 id；
  打开的会话读内存，保存的会话读 checkpoint。
- 子 Agent 的模型请求写进父会话的请求日志，带 `agent_task_id`，每个 Agent 各自按前缀增量
  存储，互不打断。

## Checkpoint / crash recovery

控制面每次关键状态变化都会触发 root checkpoint：任务建立、绑定 child session、usage
更新和终态都会保存。恢复时：

- 已完成任务保留原状态与结果摘要；
- checkpoint 中仍为 pending/running 的任务改为 failed；
- error 明确标记“进程重启、结果未知”，要求重新核实 workspace；
- 外层 pending `spawn_agent` 工具调用仍走原有 interrupted-tool recovery，不会静默重放
  可能产生副作用的子任务。

## 结果与可观测性

- 同一模型回合内多个 `spawn_agent` 可并发运行，`ToolExecutor` 按原 tool-call 顺序聚合
  结果，不按完成顺序打乱。
- Renderer 接收结构化 `agent_task` 事件，可观察 running/terminal 转换。事件和会话快照的
  `subagents` 都带子 Agent 的最终回答（`result`，最多 `RESULT_PREVIEW_CHARS` 字符），
  所以历史会话里也能看到回答。
- `spawn_agent` 可带一个短 `title`（几个词，最多 80 字符），只给人看；没有时界面取任务第一句，
  去掉路径。
- 控制面在每次模型请求入账时更新 `steps_used` 和用量，并再发一次 `agent_task` 事件，带 `started_at` / `ended_at`，
  所以运行中就能看到步数、token 和用时。厂商不返回用量时，这些数字到结束才有。
- Web 上一次委派在对话里是一张和其他工具一样的卡片，取代 `spawn_agent` 的工具卡片。连续的多个委派上方有一行
  计数和“全部停止”，卡片缩进在下面，点这一行可以收起。还没启动的委派（等审批）也有卡片，用模型给的 `title`
  命名；没能启动的保留原来的失败卡片。允许 `spawn_agent` 的审批不再另占一行。
- 有子 Agent 在运行时，输入框上方显示总进度：本回合派发的加上仍在后台运行的，回合结束后后台的还在。
- 卡片里有默认折叠的“调用详情”：完整任务、调用参数和返回的原始数据。
- 卡片展开是限高、可滚动的全文：先是全部步骤，再是回答。运行中跟随最新内容，结束后停在回答开头；用户滚开后
  不再移动。侧边栏 Overview 标签里是和它的整段对话（`SubagentTalk.tsx`）：每一轮依次是交代的话、步骤、回答，
  打开时停在最新一轮。交代的话标着“主 Agent”或“你”：和某次 `spawn_agent` 的任务对得上的是主 Agent 说的，其余是用户在面板底部说的。标题是预设名，
  普通子 Agent 用第一次的任务名。用量、模型请求、调用参数和原始数据折叠在最后。步骤在限高的滚动区里，
  运行中跟随最新一步；有回答后默认收起，没有回答时展开。Overview 的子 Agent 列表也打开这里。嵌套的子 Agent 在父级详情的步骤里，点击进入
  它自己的详情，对话里没有单独的卡片。
- 没有正常完成的子 Agent 不显示“回答”：`result` 里的进度摘要是给父 Agent 的，界面只写停下的原因。被停止的
  委派不标红；用完步数的在控制面里仍是 `failed`，界面显示“步数用完”，也不标红。子 Agent 自己的审批记录只作为
  它的步骤出现，不进父对话。
- 单次委派的读取和等待走 `wait_agent`（`timeout=0` 立即返回当前状态和完整结果），协作取消走
  `cancel_agent`，标识是 `agent_task_id`。
- 树视图是有硬截断的摘要，避免把整棵树的完整输出重新灌入上下文。
- 完整单任务结果只通过对应 `spawn_agent` 返回，并受 `max_result_chars` 限制。
- Episodic Memory 会保存紧凑的子 Agent 执行摘要，供以后回忆执行经验。

## 后台 Agent

- Root 可以在 `spawn_agent` 中设置 `run_in_background=true`，调用会立即返回
  `agent_task_id`，不占住当前 ReAct 轮。这个 id 标识一次委派，它结束后接着做时仍是同一个 id，
  结果里另有 `answers`：这次的结果回答的是哪句话（`description` 一直是最初的任务）。
- 后台 worker 只运行隔离的子 Session；只有 REPL 主线程能重新调用 root
  `Agent.run`，因此不会并发改写 root transcript。
- 任务进入终态后，worker 只投递内部 `TASK_DONE`；REPL 主线程通过 `TaskService`
  读取真实状态，再生成带 `agent_task_id` 或 `command_id` 的 runtime event。
- 通知走 `Agent.run_runtime_event`，不会伪装成新用户输入：原 user goal、Plan、Verifier
  证据边界和 root turn id 都保持不变，也不会额外召回记忆。
- 若 root 收口时仍有后台 Agent，Episodic/Semantic Memory 会延迟到当前 turn 的最后一个
  后台任务完成并被吸收后再写入，避免把 `running` 状态固化成永久 episode。
- 主会话退出时会向所有在途任务传播取消，等待短暂宽限期后关闭 executor。

## 追加要求

主 Agent 用 `spawn_agent` 的 `agent_task_id` 让一个已有的子 Agent 接着做，填 `new` 就是新开；用户走 `SessionService.message_subagent`（`POST /sessions/{id}/agents/{task_id}/message`、
网页详情底部、`/tasks tell`）走同一段代码 `application/agent/subagent.py`，只对主 Agent 直接派出的子 Agent 有效。

- 为什么是一个工具：分成新开和续聊两个时，gpt-6-luna 在该续聊的例子里一次也没直接续上（0/12）。只在工具说明里写规则也不够，
  所以每次的结果里都带一句 `go_on`（`how_to_go_on`）：纠正、追问、下一步给原来的那个，客观审查给新的。加上后该续的续上 19/20，该新开的没有误续。
- 接着做还是新开由主 Agent 判断，预设和普通子 Agent 是同一条规则：追问或要改它做的，接着做；另一件独立的事、同时做的、审查它的成果，新开。这一项必填：写成“不填就是新开”时，真实模型对“明天呢”这样的追问多半直接新开。规则写在工具说明里，也随每次结果（`how_to_go_on`）再说一遍。
- 压缩对话时，`compact_carry.py` 的 `<subagents>` 列出还能接着做的（编号、名字、最近做的事），摘要本身不负责记编号。
- 默认等它做完再往下，和新开时一样；`run_in_background` 才放到后台。用户直接说的总在后台。
- 网页上每叫一次是一张卡片，展开只显示那次的步骤和回答，早先的没有步骤（`atCall`），侧边一个子 Agent 一行，写“N 次”。
- 正在运行：消息放进控制面的收件箱，子 Agent 在两步之间读取。它写完回答后再取一次，取空的同时停止接收
  （`take_messages(last=True)`），所以消息要么被读到，要么走“已经结束”这条路，不会丢在中间。
- 已经结束（包括失败、取消、用完步数）：`AgentControlPlane.reopen_task` 重新打开同一个任务，`rounds` 加一，新的子会话从保留的
  `DelegatedTranscript` 接着跑，先补上被打断的工具调用。步数和 token 只算进当前 user turn 的预算，早先的记在
  `earlier_steps` / `earlier_tokens`。记录随会话保存，重启后也能接着做；只保留最近 `TRANSCRIPTS_KEPT` 个。
- 自定义子 Agent 按原来的定义重新取工具和模型，定义已不在就报错，不换成普通子 Agent。模型变了时去掉消息里的 `provider_state`。
- 用户直接追加的内容记在 `user_messages`，结束通知里带给主 Agent。通知按 `round` 去重，每次结束都会通知。
- 在主 Agent 的回合之外接着做时，用 `DirectoryExecutionCoordinator.join` 和本会话共用目录，其他会话占用时等待。
- 起步和接着做是同一个 `ChildRun`（`child_run.py`）。

## 独立目录

`spawn_agent(isolation="worktree")` 只在 Git 项目里可用。`domain/gateway/agent_worktrees.py` 是接口，实现在
`infrastructure/workspace/agent_worktrees.py`。

- 起点是当时目录里的全部内容（没提交的也算，忽略的不算），存成一个只有子 Agent 分支才有的提交，主目录的暂存区不变。
  目录在 `~/.wright/worktrees/<项目>/<会话>-<任务>`，分支 `wright/<会话>-<任务>`；`.worktreeinclude` 和用户批准过的准备命令
  与会话 worktree 相同。
- 子 Agent 的会话不记改动（`Session.records_changes`），也不占用主目录。结束时记下改了哪些文件；没有改动就删除目录。
- 合并（`merge_agent`，或 `POST /sessions/{id}/agents/{task_id}/merge`）逐个文件比较三份内容：起点、子 Agent 的、主目录现在的。
  只有子 Agent 改过的直接采用，两边都改过的用 `git merge-file`。结果作为本次调用的改动记进会话，可以回退；不暂存、不提交。
- 有冲突时，界面上的合并不改任何文件，只返回冲突列表。`merge_agent` 在文件里写入两个版本的标记，并告诉模型先解决；删除与修改冲突、
  二进制文件保留主目录的版本，子 Agent 的版本留在分支上。
- 写入前再核对一次主目录，期间有人改了同样的文件就放弃，什么都不写。
- 临时索引必须保留原索引的修改时间，否则 Git 会把刚好同一时刻、大小不变的修改当成没有修改。
- 删除会话时收回目录；没合并的改动提交到它的分支上保留。

## 谁拿到哪些工具

`application/execution/roles.py` 的 `tools_for_role(tools, role, only)` 是唯一决定某个 Agent 工具集的地方：

- 工具只在 `Tool.roles` 上声明自己能给哪些角色，不声明就只给 root。
- `only` 是自定义子 Agent 列出的工具名，在角色的工具里再挑一部分；列了角色拿不到的工具就报错，不忽略。
- 传入的 `tools` 总是父 Agent 自己的那一份，所以每一层只会变少。定时任务先按 `durable` 选一次，它的子 Agent 再从
  结果里选，因此也没有 `knowledge_search`。设置里关掉的工具（`tools.disabled`）在选择前就去掉了。
- `AgentProfile` 不再列工具名，只放步数上限、能否提问、能否委派这类运行方式。选好的结果是 `CapabilitySnapshot`。
- 会话里关掉的 MCP 服务器，父子共用同一份列表，运行中的子 Agent 也立即不能用。

## 自定义子 Agent

用户在 `~/.wright/agents/<name>.md` 或项目的 `.wright/agents/<name>.md` 里定义子 Agent，用法见
[用户指南](../zh-CN/subagents.md)。

```text
agents/<name>.md
  storage/agent_definitions.py   解析、校验、项目目录优先
        │  IAgentDefinitions
会话组装
  make_spawn_agent_tool          读一次目录，把名称和描述写进 spawn_agent 的说明，并加上 agent 参数
        │
spawn_agent(agent="…")
  再读一次文件 → tools_for_role(…, only) → 换模型 → 建立委派任务
```

- **只收窄。** 定义不能改权限、沙箱、步数或深度。授权仍继承父会话，子 Agent 的每次工具调用照常审批。
  它也不能再委派。
- **信任和项目 skill 一样。** 项目文件直接生效，同名时优先于用户的。正文作为单独一节放进子 Agent 的系统提示，排在
  Wright 的规则之后，不替换规则；根 Agent 只看到名称和描述。项目可以指定模型，但只能是用户已配置的厂商，
  和项目可以设置 `llm.model` 一致。
- **有问题就不启动。** 坏文件、未知字段、未知工具、用不了的模型都在建立委派任务之前失败，错误里写明原因，并要求模型
  告诉用户，不要改派工具更多的普通子 Agent。未知字段也算错误，因为把 `tools` 拼错就会变成不限制；`tools:` 留空
  意思不明，同样拒绝。
- **坏文件仍占住名字。** 项目里的坏文件不会让同名的用户定义顶上来，否则拿到的工具可能比文件想给的多。这一点和
  skill 不同：skill 不决定工具，坏的跳过即可。
- **会话内说明固定，文件实时读取。** 和 skill 目录一样，新增的定义下一个会话才列出来，改过的内容下次委派就生效。
  没有任何定义时，`spawn_agent` 的说明和参数与原来完全相同。
- 定时任务不提供自定义子 Agent，和它们没有 skill 的理由相同：流程应写进任务的 prompt。
- `~/.wright/agents` 和 `~/.wright/skills` 一样受保护，沙箱里的命令不能改。

## 当前有意保留的边界

- 所有 Agent 共享 workspace。文件工具有进程内路径锁，但控制面无法理解任意 shell 的
  语义冲突；只有互相独立的任务才应并发委派。
- 子 Agent 不持有长期 Memory 和 `ask_user`。需要人的信息必须回报父 Agent，由 root
  决定是否询问。
- Python 线程无法强制终止正卡在不可中断第三方调用中的 worker；取消依赖
  Agent/工具在边界点协作检查。
