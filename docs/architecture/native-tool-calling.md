# 原生工具调用

## 请求与执行循环

1. `protocol.encode_tools` 把模型可见工具放入 API `tools` 参数；
   过长或含特殊字符的 MCP 名称使用稳定别名，执行和权限仍使用原名。
   内置文件和 Shell 工具名为 `read`、`write`、`edit`、`glob`、`shell`。旧名
   （`read_file`、`write_file`、`edit_file`、`list_directory`、`ls`、`execute_command`）
   只在 `domain/model/tool_names.py` 一处映射：模型回放旧名、checkpoint 中的调用、
   权限规则（含已保存的授权文件）、钩子 matcher 和 skill `allowed-tools`
   读入时换成新名，只输出新名。旧规则按新名匹配，范围不变，不会因改名失效。
   后台命令的 `get_command`、`wait_command` 合并为 `shell_output`（带 `timeout`
   时先等待），`terminate_command` 改为 `shell_kill`，同样登记在这张表里。
   `list_commands` 并入 `shell_output`，`get_agent` 并入 `wait_agent`，定时任务的读取和等待并入 `list_schedules`，也在表里。
   `pause_schedule`、`resume_schedule`、`cancel_schedule_run` 的参数或范围不同，不做别名：接替它们的
   `update_schedule`、`cancel_schedule` 能做得更多，所以旧的“禁止”和“询问”规则照样管住新工具（`WIDER_TOOL_NAMES`），
   旧的“允许”规则不放行新工具。
   计划工具 `create_plan`、`replan`、`get_plan` 已删除，`update_plan` 改为提交
   完整的步骤列表，每步只有标题和状态，新列表直接换掉旧的（与 Codex 一致）；不要的步骤从列表里去掉。
   标题没变的步骤沿用原来的计时，没有一个标题相同就算新计划。未完成的计划会带到下一轮用户消息，
   本轮更新前不参与完成检查。参数形状不同，不做别名，模型调用旧工具会收到“不可用”错误后改用新工具。
2. `llm.py` 接收 `assistant.tool_calls`，按索引拼接流式函数名和参数；
   保留供应商调用 ID、正文、可用的推理字段和结束原因。
3. `protocol.parse_turn` 严格解码工具参数。有工具就执行；无工具的正文就是回答。
   正文即便恰好是 JSON，也不会被解释为控制指令。
4. `executor.py` 继续承担参数校验、权限、超时、并发和结果收集。
5. `util.build_tool_results_messages` 为每个调用生成一条 `role=tool` 消息，
   用 `tool_call_id` 配对，再请求模型继续。

模型可同时输出说明文字和工具调用。工具定义逐请求传入，不在共享客户端上修改；
因此主 Agent、子 Agent 和记忆查询不会互相覆盖工具列表。

## 会话记录与请求投影

现有会话 checkpoint 和 lifecycle trace 仍保留：

- `message_records`：实际发送的原生 assistant 消息与 tool 结果消息。
- `turns[].parsed`：程序整理的正文、工具名称、参数、结束原因及最终答案。
- `tool_executions`：按调用 ID 保存执行状态、完整结果和错误。
- lifecycle trace：模型调用耗时、工具执行事件、用量和完成验证事件。

`parsed.final_answer` 等是程序内部记录字段，不再要求模型生成这个信封。
`reasoning` 只记录供应商实际返回的推理内容；它不代表模型完整的内部思考。
模型有时把一个工具的参数写在另一个工具名下，例如只带 `file` 去调 `shell`。参数里没有一个属于被点名的工具、并且本轮只有一个内置工具能接受这组参数时，Runner 在记录回复之前就把工具名改对（`intended_tool`、`rename_call`），后面的权限检查、执行、记录和回传给厂商的历史都以改后的为准。能对上多个工具时不猜，报错并列出它们。MCP 工具不参与。
工具结果有两份：`ToolResult.data` 是界面和执行记录用的结构化数据，`to_model_dict()` 是模型读到的内容，里面不带空字段。同样的事实写成文字省得多时，工具另给一份 `model_data`：`grep` 和 `code_lookup` 按文件分组，路径只写一次，下面每行是 `行号: 内容`（`grep` 的上下文行是 `行号- 内容`）；`glob` 每行一个路径（不给 `pattern` 就是列出一个文件夹）。以前每条匹配都重复路径和字段名，小窗口里会把读过的文件挤出去，模型只好重读。

对话里存的结果是 JSON，发给模型时（`domain/model/llm/tool_text.py`，三个适配器共用）把其中转义最多的一段文字移到 JSON 后面原样发出：
转义多占 2%～11% 的 token，而且模型写 `edit` 时要的正是原文。文件里的内容不会因此变成指令，系统提示词照样把工具结果当数据。
上下文压缩只作用于当次请求投影：它折叠可丢弃的旧工具结果正文，保留角色和调用 ID；完整结果仍在执行记录中。带 `retention=instruction` 的结果（技能正文、`tool_search` 返回的 schema）不会被换成占位符。
折叠按批进行：请求超过水位线时，从最旧的结果起一次折到水位线的三分之二（75% 时折到 50%），之后这批保持不变；折叠后的请求再次超过水位线才追加下一批。这样折叠边界不会每次请求都后移一格，提示缓存只在加批那一次失效。最近 3 条看过的结果、每条指令的最新版本，以及模型还没看到的结果（最后一次回复之后返回的）不折。只有这些新结果加起来连上下文上限都放不下时才从最大的折起，占位里写明模型没见过它；这些消息 id 存在会话里（`unseen_results`），重启后占位也不会改说“看过”，隔久了再继续时也不把它们留在外面。用户对 `ask_user` 的回答是用户的话，从不折叠。

隔了很久再继续时（`application/agent/long_pause.py`），服务商的缓存多半已经失效，整段对话都要重新付费，所以这时把旧工具结果留在请求之外不再多花什么。
不调用模型：最近 3 条或约 1 万 token 的结果、300 token 以下的短结果、指令和用户的回答留下，能省 2 万 token 以上才做。对话里说过的话都在。留在外面的消息 id 存在会话里
（`left_out_results`），之后的请求和重启后都用同一份开头，新的缓存因此有效；完整结果仍在记录里。自动压缩关着时不做。

不管是停久后留下的还是窗口快满时折叠的，都能再看：文件可以重读，命令却可能已经给出别的结果，所以占位里写明消息 id，主 Agent 可以用 `read_result`（`application/tool_execution/read_result.py`）从会话记录里原样取回当时的内容，不重跑，也不另存一份。
记录里是模型当时收到的内容，当时就截掉的部分取不回来。对话总结之后，占位也没有了，所以总结前面附一份目录（`compact_carry.py` 的 `_earlier_results`）：最近最多 40 条命令、网页、子 Agent 和 MCP 的结果，每条一行，命令在前、编号在后。编号容易看错，所以取回的内容里写明它是哪次调用的结果。
这个工具只在有结果留在外面、被折叠或列在总结的目录里时才出现在请求里（第一次折叠的那次请求就带上，那时缓存本来就要失效），平时不占 token，也不算进积木的占用；子 Agent 没有它，占位就不提。
请求反正要变，就一次整理完：中途加的工具和说明挪到开头，提醒重新放，常驻记忆重新读。`tool_search` 搜出来的工具，
最近三条用户消息以来没用过的也留在外面，要用时再搜。用户装上的积木不受影响。省不到 2 万 token 时什么都不动。

“很久”按服务商算（`long_pause_seconds`）：Claude 和 Kimi 官方说最多留 1 小时，所以是 1 小时；其他是 3 小时。
3 小时来自 ChatGPT 登录的真实使用日志：停顿 1 小时内缓存都在，1～3 小时 11 次里在 9 次，3～12 小时 9 次里只在 2 次。

工具能看到发起调用的那次请求（`ToolRuntime.last_request`）：
- 哪些调用的结果当时完整地在请求里。`read` 只在上次读取的内容仍在模型眼前时才回“未变化”；内容被折叠或写进摘要后，再读会重新给出全文。
- 这次回复的每条结果大约能占多少 token。同一次回复的结果平分折叠起点之前的空位，至少有可用窗口的四分之一。`read` 要的 `max_chars` 超过这个数时会截断，并说明从哪里接着读；从头接着读完的各段合起来算读过整个文件。`grep` 到了这个数就停下，并说明可能还有。

改文件前要先读过它。读过什么记在进程内（`FileView`）；会话在新进程里继续时，由保存的 `read`、`write`、`edit` 记录还原（`infrastructure/tools/file/history.py`），所以不用重读。改之前仍比较内容，别人改过的文件照样要求重读；只读过一部分的不还原。

摘要压缩（`/compact [说明]`，或 `llm.compact_strategy` 触发的自动压缩）把到目前为止的对话以纯文本交给摘要模型（`llm.compact_model`，默认会话模型），结果存成一条 `source=compact_summary` 的 user 消息。之后的请求只由系统提示和最近一条摘要及其后的记录组成；被总结的记录仍留在 transcript 和时间线里，时间线在摘要处显示一条可展开的分隔线。摘要失败时对话保持原样：手动命令报错，自动压缩记日志后照常发送请求。默认的 `fold` 策略下，只有折叠后仍超过上下文 90%（或阈值更高时超过阈值）的请求才写摘要，模型还没看到的结果不计入（放得下时先给它看）；`summary` 策略在阈值处直接写摘要。

服务商仍可能以“太长”拒绝请求，因为登记的上限或本地估算不准。自动压缩开着时，`ModelTurnRunner` 会缩短请求再发，连第一次最多发 3 次：

- 报错里写明了上限，就用这个数重新组装请求，按上面的规则折叠或写摘要。这个数只在当前会话里、换模型之前有效；比模型已经接受过的输入还小时不采用。
- 没写明，或重新组装后没有变短，就直接写摘要。
- 已经收到部分回答、对话只有一条消息，或系统提示和工具本身就超过上限时不重试，直接报错。

摘要是转述，不能靠它保证原样的内容由 `compact_carry.py` 直接抄在摘要前面，和摘要存在同一条记录里。摘要放最后，模型才会以它为准判断哪些已经做完：

- 用户自己写的消息和对提问的回答，从最新的往前取，最多 20,000 token；附加的文件内容不算。
- 加载过的技能，每个取最近一次的前 5,000 token，合计 25,000，先丢最早加载的。
- 最近改过的 5 个文件的路径，以及还在运行的命令和子 Agent。
- 能用 `read_result` 取回的旧结果目录，最多 2,000 token，命令里的密钥会遮住。侧边对话的编号不同，所以不带这份目录。

窗口小时，消息和技能各自最多占窗口的十分之一。再次压缩时从原始记录重新抄，不会越积越多。项目规则、计划和工具说明每次请求都会重新给出，不用抄。时间线上只显示摘要本身。

同一回合里，自动摘要连续失败 2 次，或连续 3 次刚写完又满，就不再自动写，并告诉用户；下一回合重新计数，`/compact` 不受影响。改摘要提示或保留内容后，用 `scripts/compaction_eval.py` 检查真实模型压缩后还记得什么。

写摘要的请求按摘要模型的上限裁剪：先截短工具结果和回复，再去掉中间部分，保留开头（最初的要求或上一次的摘要）和结尾。仍被拒时减半重试，最多 3 次。写摘要期间可以按停止。

## 延迟工具：官方加载

不常用的工具（内置的一部分和全部 MCP 工具，标了 `defer_to_model`）用不到时不占请求。
服务商能把搜到的工具直接加载进来时：

- 请求开头只有常用工具和一个 `tool_search`，没有占位，也没有 `call_tool`。
- 系统提示词的 `# More tools` 一节按组列出工具名，每组最多 30 个。内置工具的组是积木，MCP 工具的组是
  server；没装的不出现，没选图片模型时也不列图片工具。只写每组是做什么的更省，但选错的次数明显更多。
- 内置工具里，每次请求都带的只有几乎每次都用到的：读、写、改文件，`shell`，`spawn_agent`，
  `web_fetch`、`web_search`，`ask_user`，`load_skill`，记忆的写、搜、读，以及接了知识库时的 `knowledge_search`。
  打开网页（`browser_open`）、看和停后台命令、子 Agent 的后续操作（等、追问、合并）都是用到才加载，要用时结果里会提到它们的名字。
- `update_plan` 平时也是用到才加载：模型不列清单也能跟住长任务，Codex、OpenCode 和较新模型上的 Claude Code
  默认都不给。计划模式要靠它记录步骤，所以带着；进过计划模式的会话之后一直带着，免得来回变动损失缓存。
- 命令能搜文件时不带 `glob` 和 `grep`（`shell_searches`），与 Claude Code、Codex 一致。没有 `shell` 的 Agent、不用沙箱的会话和 Windows 上仍然带。
- 模型先选 `group`，再用 `names` 或 `query` 在组里找，搜索由 Wright 在本地做；组里没有就找全部。
- 找到的工具按名称直接调用，参数校验、权限和审批都不变。

transcript 里始终是普通的工具调用和结果，发送时才转成各家的格式（`domain/model/llm/tool_lookup.py`、
两个适配器），所以重启、换模型后照常可用；压缩折掉搜索结果后要重新搜。

| 传输 | 条件 | 发出的格式 |
|---|---|---|
| `responses` | OpenAI，GPT-5.4 及以上 | `tool_search`（`execution: "client"`），结果是带完整定义的 `tool_search_output` |
| `messages` | `api.anthropic.com`，Claude 4.5 及以上 | 延迟工具带 `defer_loading` 放进 `tools`，搜索结果是 `tool_reference` |
| 其他 | | 不用这一套，见下一节 |

Claude 的延迟定义虽然发出去了，但模型在引用之前看不到，所以不计入上下文；完整请求页面把它们单独列为
“模型还看不到的工具”。服务商拒绝这种格式时（400 或 422），这次请求改为把已找到的工具直接列出来重发，
之后这个地址和模型都用占位，不报错给用户。

## 延迟工具：占位 schema、`tool_search` 与 `call_tool`

其他服务商没有加载的办法。实测去掉占位、都经 `call_tool` 调用，有的模型几乎选不对工具，所以保留占位。

`defer_to_model=True` 的工具（MCP、定时任务、子 Agent 管理、部分记忆工具等）
已注册、受权限约束，但完整 schema 不进入请求的 `tools` 参数。`encode_tools`
只给它们发一个占位：真实名称、描述的第一句和精简参数（类型、枚举、必填项，以及 80 字符内的
参数说明），简单的工具不用先查就能一次调对。参数带嵌套对象、组合关键字，或精简后仍超过 600 字符
的，参数只写 `{"type": "object"}`，要先用 `tool_search` 取 schema；这条提示只在系统提示词里
说一次，不在每个占位里重复。
模型这样使用它们：

1. `tool_search(query | names | name)` 返回匹配工具的完整 schema（名称、描述、参数；`name` 是只查一个时 `names` 的写法），
   每项带 `invoke`：`direct` 或 `call_tool`。结果带 `retention=instruction`，
   `retention_key` 是 `tool_search:` 加排序后的工具名，压缩时保留；超过水位线折叠时，
   同一组工具较早的副本标成 superseded。
2. `invoke=direct` 的工具用真实名称直接发起原生调用。`ToolDispatchService` 用真实
   schema 做 jsonschema 校验，不用占位 schema。模型没先搜索就直接调用时，校验失败的
   结果里附上完整 `parameters`，同样带 `retention=instruction`，下一次即可改对。
3. 延迟工具超过 `DEFERRED_STUB_LIMIT`（64，见 `domain/protocol.py`）个时，超出部分
   不发占位，只能经 `call_tool(name, arguments)` 调用。内置延迟工具先占名额，MCP 工具
   排在后面，所以溢出的总是 MCP 工具的尾部。上限是为了给服务商的函数个数上限
   （`MAX_FUNCTIONS_PER_REQUEST`，按 OpenAI 每次请求 128 个）留出基础工具的位置：
   基础工具很多时，占位名额再缩小到 128 减去基础工具和 `tool_search`、`call_tool`
   两个位置。另外，标了 `stub_to_model=False` 的延迟工具从不发占位，同样只经
   `call_tool` 调用；用于很少用到的一族工具（目前是定时任务的 10 个工具），省下
   每次请求的占位 token。只有存在这类不发占位的工具时 `tools` 里才有 `call_tool`。
   `tool_search` 的描述只列出这些不发占位的工具名：有占位的工具已经出现在
   `tools` 里，不再重复列出。
4. 两条路径共用分发层的同一套流程。`call_tool` 在任何检查之前还原成真实调用：交互模式、
   MCP 开关、能力快照、参数校验、钩子、出口检查、权限和审批都按真实工具名执行，
   事件和 trace 里也是真实工具名；transcript 保留模型实际发出的 `call_tool` 调用。
   有的模型会混用两种写法，两种都执行：直接用名称调用没有占位的工具，和用 `call_tool`
   包一个 `tools` 里已有的工具，含义都很明确，检查也完全相同。名称未知、指向 `call_tool`
   自身或 `expose_to_model=False` 的工具时，只让这一个调用失败。

为什么这样做：`tools` 参数排在服务商前缀缓存的最前面，改动它可能让整段缓存失效。
占位 schema 在整个会话里固定不变，发现新工具只往 transcript 末尾追加内容，不改 `tools`，
也不需要"已激活集合"、上限和淘汰。模型用原生方式调用真实名称，比间接的 `call_tool`
更稳；`call_tool` 只兜底超出上限的部分。占位和查找不依赖任何服务商的 beta 能力。
参数校验本来就由 Wright 在执行前用 jsonschema 完成（请求里发的是 `strict: false`），
所以占位 schema 不会让校验变弱。

基础工具（文件、shell、计划、网络、`spawn_agent` 等）直接调用。模型调用一个既不在本轮
`tools` 里、也不能经 `call_tool` 到达的名称时，这一个调用收到失败结果，
同一回合的其他调用照常执行，不算无效回合。

## 交互模式和 MCP 开关不改 `tools`

Ask/Plan 模式不再从 `tools` 里隐藏工具，关掉的 MCP server 的占位也照常保留。
`AgentPromptManager.visible_schema_tools` 只按"有无技能"决定是否列出 `load_skill`，
所以切换模式、开关 MCP server 都不会让缓存失效。这两类限制通过两处生效：

- 请求里的临时提醒，不写入 transcript：Ask/Plan 下有 `<interaction-mode>`
  （`workspace/modes.py` 的 `mode_notice`），有 server 被关掉时有 `<mcp-servers-off>`。
  摆放位置见[临时提醒的位置](#临时提醒的位置)。
- 执行层照旧拦截：分发层的 `tool_visible` 检查、MCP 开关检查，以及权限层
  按模式限制的操作（`domain/policy/permission/limits.py`）。被拦下的调用返回失败结果，说明当前模式或哪个 server 已关闭，
  以及替代做法。`tool_search` 不返回已关闭 server 的工具。

计划里留着没打勾的步骤不影响结束回合，完成检查（`domain/policy/verifier.py`）不看计划。
用户批准后调用 `SessionService.start_plan`：切回 Agent 模式，再发送一条开始执行的消息。
网页的按钮、终端和编辑器的 `/start` 都走这个入口。不用工具来请求批准，所以计划可以隔天再开始，
也可以在另一个界面里开始。

代价是模型仍能看到被禁止工具的名字，偶尔会去试一次；安全性不受影响。关掉 server
也不再省掉它的占位 token（MCP 页的 token 数照实计入）。于是 `tools` 在整个会话里
保持逐字节不变，例外是换了积木，或 MCP server 的工具真的变了，见下一节。

## 工具中途增减

服务商按请求开头匹配缓存，开头就是工具列表和 system prompt。所以这两样保持会话开始时的样子，
后来的变化写成一条消息，接在当时最新的消息之后，以后每次请求都留在原位。
`application/agent/tool_changes.py` 的 `follow_tools` 比较上一次和现在，决定写什么：

- 新增或定义变了的工具带上完整定义（延迟工具仍是占位）；拿掉的工具只说明不能再用，
  模型仍去调用时由分发层拒绝。
- 新工具写成“加到你已有的工具里，原来的都还能用”。只写“从现在起可用：X”时，gpt-6-luna 会以为只剩 X，
  加过两次工具后就否认第一次加的。改这段话时把 `_WORDING` 加一，旧会话才会换成新写法。
- 随工具出现的说明段落、新出现的带标题的节（如 Skills）也放在这条消息里。原来就有的节变了或
  没了，在开头就地更新：旧的项目指令不能留在请求里。常驻记忆块照旧在开头。
- `suggest_blocks` 只是少列几块时不重发。
- 还没有回复、刚压缩过、隔了很久做过整理，或 Wright 换了版本时，全部重新放到开头。
  回退时，跟着被撤消息的变化一起撤掉，再按现状重算。

开头和变化存在会话里（`request_tools`，`domain/model/session/request_places.py`），重启后仍在原位。
按服务商加载“搜出来的工具”的方式各存一份，换模型不影响。换到不支持中途变化的模型时，只在发送时全部放开头，不改存下的那份，换回来接着用。
提醒的位置也存（`placed_reminders`），但只存原文的指纹：提醒会引用长期记忆，忘掉的内容不能留在会话文件里。
常驻记忆块因此也不存：会话里新记了常驻规则后重启，开头会变一次。

内部消息是带 `tools_added`、`tools_removed` 的 system 消息（`domain/model/llm/tool_changes.py`），
不写入 transcript，由各传输层编码成服务商自己的格式：

| 传输 | 条件 | 发出的格式 |
|---|---|---|
| `responses` | OpenAI，GPT-5.4 及以上 | `additional_tools` 输入项，后面跟一条 developer 消息 |
| `messages` | `api.anthropic.com`，Opus 4.8 和 5 及以上 | `role: system` 消息里的 `tool_addition`、`tool_removal`，beta `inline-tools-2026-09-15` |
| 其他 | | `with_tools_upfront` 并进开头的 `tools` 和 system prompt |

Claude 要求这条消息在用户回合之后、下一次回复之前，编码时会挪到这个位置。服务商以 400 拒绝时，
记住这个地址和模型，改成放在开头重发；用户看不到这次失败。

## MCP server 的工具可以中途变化

连得慢的 server 不拖住会话启动（`START_WAIT`），之后连上、断线重连后工具不同，或收到
`tools/list_changed` 时，`composition/mcp_tools.py` 的 `SessionMcpTools` 在两次模型请求
之间换上新列表，从不在一次请求或一批工具调用中间换：

- 只有名称、描述或 schema 真的变了才换，所以断线重连不影响请求；真的变了见[工具中途增减](#工具中途增减)。
- MCP 工具放回原来的位置，设置里关掉的工具仍然去掉，子 Agent 从同一份列表开始。
  已在运行的子 Agent 不会中途换。
- 有 server 连不上时，请求里有临时提醒 `<mcp-servers-unavailable>`，只含配置里的名字和
  Wright 自己的状态词。server 给出的错误文字只给用户看，不进请求。

server 给的 schema 不合法或含远程 `$ref` 时，发给模型的是不限制参数的对象，参数由 server
自己检查。校验参数时从不联网取 `$ref`。权限和审批不受影响，仍按真实工具名执行。

## MCP 调用的取消和重连

`infrastructure/tools/mcp_connection.py` 的 `McpConnection` 为每个 server 保持一条连接：

- 超时和用户停止都会发 `notifications/cancelled`（SDK 不会自己发），并立即返回。
- 连接断开后，下一次调用先重连。只有确定请求没有送达时才重发一次；可能已送达的调用报告失败，
  由模型决定是否重试，避免重复产生副作用。
- 本地 server 在自己的进程组里运行，关闭会话时结束整个组。stdout 上的杂讯丢弃，stderr 只留
  末尾一段，用来说明启动失败的原因。

旧 checkpoint 里的 `active_deferred_tools` 字段在加载时忽略。

## MCP 参数的本地校验

schema 由 server 提供，所以校验不能被它拖住（`application/tool_execution/validation.py`）：

- 模型看到原样的 schema；其中的正则在本地既不编译也不执行，因为 Python 的 `re` 不能中途停。
- 只有正则能判断的部分放行，由 server 自己检查。`not`、`oneOf`、`if`、`contains` 里含正则时整个关键字放行，
  所以本地报出的错误一定是真的。类型、必填、枚举、长度等照常检查。
- 校验步数有上限，超过就交给 server，避免层层引用的 schema 算不完。
- 内置工具的 schema 不受影响。

## 过长的 MCP 结果

超过 60000 字符的文本和所有二进制内容由 `infrastructure/storage/saved_results.py` 存进会话的临时文件夹
（`AccessScope.temporary` 的第一项），结果里留开头、结尾、路径和 `read` 续读的行列号。

- 选临时文件夹而不是产物目录：前者本来就允许本会话直接读，并随会话删除，不用改权限规则。
- 沙箱里的命令也能写这个文件夹，所以只用随机名新建文件，不建子目录，不打开已有路径，避免跟随事先放好的链接。
- 写入前替换服务器自己的凭据；二进制内容里有凭据就不保存。
- 路径同时放在 `data.saved_files`，旧结果在请求里折叠后仍保留它。
- 分叉出来的会话读原会话的文件要询问；文件清理后，旧对话里的路径会失效。

## system prompt 每次请求重新渲染

会话创建时把第一份 system prompt 写进 transcript，只作历史；每次请求都由
`agent/system_prompt.py` 的 `render_system_prompt` 按当前的工具列表、记忆说明和
角色说明重新生成，在请求副本里替换掉存下的那份，开着记忆时再加常驻记忆块。
恢复的会话因此跟着当前配置走：换了 MCP server、开了知识检索、关掉了
`memory.enabled`，提示里的 "Always available" 和记忆说明都会对上实际的工具。

渲染是确定的，同一个 Agent 的每次请求逐字节相同，不影响提示缓存；会话中途配置变了，
多出来的部分放在哪里见[工具中途增减](#工具中途增减)。

各节按变化频率从低到高排：角色、工具说明、通用规则（含行为指引）、记忆说明、
`# Skills`（技能目录）、`# Project instructions`（AGENTS.md，包在
`<project-instructions>` 标签里，项目自己的标题不会和 Wright 的混在一起），然后是
`# Environment`（工作目录、平台、日期、Git 分支），最后是常驻记忆块。环境之前的
部分对同一项目的所有会话都相同，服务商可以跨会话复用缓存；环境每个会话不同，所以
放在后面。环境、技能目录和常驻记忆块都在 Agent 开始时取一次，会话内不变，中途变化
不改前缀。只有会话里确实注册了 `call_tool` 时，提示才提到它。

`# Project instructions` 依次放个人的 `~/.wright/AGENTS.md`、仓库顶层到工作目录沿途的
`AGENTS.md`，越具体的越靠后、优先级越高；只有项目自己一份时不写来源。个人那份列在受保护
路径里，Agent 不能改，否则一次注入就能长期影响所有项目。目录里没有 `AGENTS.md` 时改读
`CLAUDE.md`，再没有就读 `.claude/CLAUDE.md`；同一目录只取一份。
`AGENTS.local.md`（或 `CLAUDE.local.md`）和 `.claude/rules/` 另外加上；带 `paths` 的规则只列路径。

`@路径` 引入的文件排在引入者前面，这样引入者自己的话优先（`infrastructure/storage/instruction_files.py`）。
仓库可能来自陌生人，而这些内容不经询问就发给模型，所以项目文件只能引入仓库以内的文件，
凭据文件一律不读；只有个人那份可以引入任意位置的文件。

这些文件在每个回合开始时核对修改时间，变了才重读：没变时前缀不变，缓存照常命中；回合
进行中不换。子 Agent 启动时按自己的工作目录读一次，否则它改代码时不知道项目约定。

子目录里的 `AGENTS.md` 只列路径（最多 30 个，不含 Git 忽略的），正文由 Agent 在改动对应
目录前自己读：多数任务用不到它们，写进提示会白占上下文。不是 Git 仓库时不列。

## 临时提醒的位置

计划、交互模式、MCP 状态、记忆召回和回答偏好都以 user 消息发给模型，但不写入 transcript。
各家的缓存都按请求开头匹配，所以提醒不能每步都挪到末尾，否则每一步都要重付整轮的费用。
`application/agent/reminders.py` 的 `place_reminders` 决定位置：

- 提醒第一次出现时放在当时最新的消息之后，后面的请求保持原位，只在末尾追加。
- 内容变了或不再成立就从请求里撤掉，新的放到末尾；这会损失一次缓存。
- 每条新的用户消息之后再放一次，短的保留旧副本，长的（超过约 300 token）移过去。
- 计划本来就在模型自己的 `update_plan` 调用里，所以只在这几种情况下补：历史里已看不到计划
  （如压缩之后）、计划是上一轮留下的、连续 10 次回复没有更新计划。补过的不撤回。
- 不会插在工具调用和它的结果之间。位置只存在内存里，重启后重新放置。

## Anthropic Messages 传输

`api.anthropic.com` 默认走 `messages` 传输：`infrastructure/llm/anthropic_client.py`
用官方 `anthropic` SDK 调 `POST /v1/messages`，编码和解码在
`domain/model/llm/anthropic_adapter.py`，不含 SDK 类型。约定与其他传输相同：

- `tools` 按会话固定的顺序编码为 `name`/`description`/`input_schema`，不发 `strict`；
  不能加载延迟工具的端点只发占位（`input_schema` 为 `{"type": "object"}`），超出上限的经
  `call_tool` 调用。中途增减的写法见[工具中途增减](#工具中途增减)。
- 第一条 system 消息成为顶层 `system`；连续的 `role=tool` 合成一条带 `tool_result`
  的 user 消息，工具图片放在同一条消息里。
- 来自该 API 的 assistant 回合把原始内容块存进 `provider_state["anthropic_content"]`，
  下次请求原样回放（含 thinking 块和 `signature`）。来自其他传输的回合按正文和
  `tool_calls` 重建，所以 Chat 与 Anthropic 端点之间可以互相续接。
- 停止原因映射：`end_turn`/`stop_sequence` → `stop`，`tool_use` → `tool_calls`，
  `max_tokens` → `length`，`refusal` → `refusal`；后两者不会触发工具执行。

缓存断点最多四个：最后一个 system 块（工具定义渲染在它之前，一起缓存）、请求末尾，
以及最近两组临时提醒之前（`ModelRequest.cache_breakpoints`，由 `ContextView` 给出）。
后者是为了下一轮撤掉旧提醒时，前面的历史仍能命中。thinking 块不能带断点，会向前找文本或工具块。
命中情况看 `usage.cache_read_input_tokens`，`provider_usage` 已把它计入
`cache_read_tokens`。

Claude 4.6 及以后的模型发 `thinking: {"type": "adaptive", "display": "summarized"}`，
推理摘要照常流式显示；更早的模型不发 thinking。会检查 thinking 块会话前缀的模型
（Fable/Mythos 5.1+，Opus/Sonnet/Haiku 5.5+）额外带
`block_binding.prefix_mismatch_behavior: "drop_block"`（beta
`thinking-binding-controls-2026-08-01`）：上下文压缩折叠旧工具结果属于改写历史，
这样只会丢掉受影响的 thinking 块，不会返回 400。每加一批折叠，断点之后的消息
缓存会失效一次，这是已知代价。

## 会话兼容与失败处理

新版只运行原生协议。checkpoint 版本从 1 升到 2；旧版会话明确拒绝加载，
提示使用 `legacy-json-react` 打开。迁移不转换、覆盖或删除已有会话，新版从新会话开始。

被截断、被过滤或缺少结束标记的响应不能触发工具执行。
无效参数不会通过补括号或抽取正文来修复；无效回合被记录并进行有限重试。
工具执行前保存 pending checkpoint；恢复时补齐缺失的结果消息，
未知结果标记为“需要先检查现场”，不自动重放可能已经完成的写操作。

JSON mode 仍用于记忆选择、记忆提取等明确需要结构化数据的查询，
不会约束普通 Agent 的整轮回答。完成门闩默认是结构化检查
（计划、未完成工具、缺失写入产物），不额外调用评审模型。

## 验证

```bash
uv run pytest -q
uv run python scripts/smoke_agent.py
uv run python scripts/smoke_subagent.py
```

原生协议测试覆盖实际 Python SDK 的流式/非流式解码、交错工具参数、
多调用 ID 配对、文本与调用并存、共享客户端隔离、无效/截断响应、
取消后的会话续用、MCP 别名和崩溃恢复。

接口依据：[OpenAI function calling 文档](https://developers.openai.com/api/docs/guides/function-calling)。
