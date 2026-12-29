# Lifecycle Hooks 与结构化 Trace

## 记录与决策

- `TraceRecorder` 是只追加的事实日志，失败也不改变 Agent 决策；
- `LifecycleManager` 把事实分发给可选 Hook；
- `pre_tool_use` hook 出错时拒绝这次工具调用（Claude Code 格式的 Hook 例外，只有写了 `onFailure: block` 才拒绝，和原产品一致）；其余事件的 hook 只有返回合法的 `decision: deny` 才能阻断，异常会写入 `hook_error` 后 fail-open；
- `pre_tool_use` 改写的参数必须重新通过 JSON Schema 与 PermissionResolver，Hook 不是后门。

事件划分借鉴了 Claude Code。Hook 有两种格式：Wright 自己的命令 Hook，和插件带来的 Claude Code Hook（见下文）。
两种都注册到同一个 `LifecycleManager`，判定、记录和投递走同一条路。

## 上下文、提示和运行方式

- **给模型的话**（`additional_context`）：`user_prompt_submit` 的跟在用户消息后面；其他事件的按 Agent 存放，
  在这个 Agent 下一次模型请求前作为 `<hook-additional-context>` 消息加入。每个 Hook 各自限长，互不挤占。
- **给用户的话**（`notice`）：显示为会话提示，不进入上下文。
- **结束本轮**（`stop`）：下一次请求前以 `error.hook_stopped` 结束。
- **运行方式**（`HookRegistration.run`）：`inline` 同步等待；`wait` 不阻塞会话打开，但第一次模型请求会等它，用户可以停止等待；
  `background` 没人等；`wake` 同 `background`，但它拒绝时会把 `HOOK_FEEDBACK` 放进会话队列，空闲的 Agent 因此继续。
  Hook 返回 `HookLater` 表示转入后台。
- 会话关闭时 `LifecycleManager.close()` 停止仍在运行的 Hook。

## 事件

| 事件 | 时机 | 可阻断 |
|---|---|---|
| `session_start` | root session 装配完成 | 否 |
| `runtime_event` | 后台 Agent 完成等内部事件进入 root | 否 |
| `user_prompt_submit` | root 用户输入落 transcript 前 | 是 |
| `agent_start` / `agent_stop` | root Agent 开始 / 候选完成或终止 | `agent_stop` 可拒绝候选完成 |
| `llm_start` / `llm_end` / `llm_error` | 主模型请求、耗时、usage 或异常 | 否 |
| `pre_tool_use` | Schema 初检后、权限检查前 | 是，可改写参数 |
| `permission_decision` | 改写后参数的权限判定结果 | 否 |
| `post_tool_use` / `tool_failure` | 工具进入成功 / 失败终态 | 否 |
| `subagent_start` / `subagent_stop` | 隔离子 Session 开始 / 候选完成或终止 | `subagent_stop` 可拒绝候选完成 |
| `pre_compact` / `post_compact` | 上下文折叠前 / 后 | 否 |
| `hook_result` / `hook_error` | Hook 自身结果 / 异常的审计记录 | 内部事件，不再触发 Hook |

`agent_stop` 被拒绝后，原因会作为反馈回到正常 ReAct 循环，连续拒绝 8 次（中间没有工具调用）后这一轮失败。
后台通知使用独立 `runtime_event` 路径，不触发 `user_prompt_submit` Hook，也不被当成新的
用户目标或新的 Episodic Memory 回合。

## Trace 格式

每个 session 写入 `~/.wright/projects/<project-id>/traces/<session_id>.jsonl`，
不写进项目源码树。`WRIGHT_HOME` 可改根目录。

每行包含 `schema_version`、稳定 `event_id`、单调 `sequence`、时间、session / root turn /
subagent 身份和有界 `payload`。记录器线程安全；恢复旧 session 时从已有 sequence 继续；若
进程崩溃留下半行，后续合法记录仍可读取。常见 secret/password/token/cookie 字段会脱敏，
长字符串、深层对象和大数组会截断。

Trace 是审计与后续 eval 的输入，不是完整 transcript，也不承诺能重放外部副作用。

## 请求日志

Trace 里的 `llm_start` 只记计数，不记内容。要看某一次模型调用实际发了什么，另有请求日志：
每个 session 写入 `~/.wright/projects/<project-id>/requests/<session_id>.jsonl`。

- 每次请求一行，只存和上一次请求相同的前缀条数（`keep`）和之后的条目（`append`）；
  工具列表按内容哈希只存一次。读取时从文件开头重放。新进程的第一行总是完整请求，
  崩溃留下的半行会被跳过。
- 回复另起一行（`kind: response`），带正文、思考、工具调用、耗时和 usage。
- `sent` 记下这次是怎么发出去的：传输方式、模型、思考强度等参数、图片有没有一起发，不含请求头和 Key。
  请求行里的是发送前的预计，回复行里的是 `LLMClient` 真正发送时报告的（可能换了计划模型，或去掉了图片），以后者为准。
  视图和“复制请求 JSON”用它和同一套 adapter 重新编码，所以看到的就是发出去的内容：
  系统提示按原顺序，工具带外层格式，工具结果带外壳；只有图片用名字代替 base64，加密的思考只写长度。
  没有 `sent` 的旧记录按记录的传输方式编码，参数只显示模型。
  视图按发送顺序分栏：系统提示（含 Skills 目录和常驻记忆）、工具（含 MCP，每个服务器一行）、每一轮对话。
  请求时临时插入的召回记忆、计划和提醒算在所在的那一轮里。
- 请求 id 写进这一步 assistant turn 的 `parsed.request_id`，时间线按用户回合找出这一轮的所有请求。
  Web 控制台在每轮回复的操作栏里打开“查看模型请求”，用和 Context 面板相同的完整请求视图展示，
  可以在这一轮的多次调用之间切换，token 总数用服务商对这次调用的实际计数。
- 保留天数由 `logging.request_days` 决定（默认 14，0 表示不记录）；运行时启动时删除超过期限未写入的文件。
  `--no-session-persistence` 时不记录。
- 子 Agent 的请求也写进父会话的文件，带 `agent_task_id`；增量按 Agent 分开计算，
  子 Agent 的请求夹在中间不会让主 Agent 的下一次请求整份重写。
- 记录失败只写日志，不影响这一轮。

## 配置命令 Hook

用户自己的命令 Hook 要显式指定，仓库自带的要先批准（见[仓库自带的 Hook](#仓库自带的-hook)）。复制或修改 `examples/lifecycle-hooks.example.json` 后，
启动时传 `--hooks-config`，或在用户设置里写 `hooks.config`（环境变量
`WRIGHT_HOOKS_CONFIG`，Web 设置页 Tools → Lifecycle hooks）。命令行参数优先。`hooks.config`
只能写在用户设置文件里，项目文件不能设置；它是 fail closed 的路径，文件不存在或解析失败时
会话直接报错，不会在没有 Hook 的情况下继续运行。

```bash
python -m wright.main --hooks-config path/to/hooks.json
```

这一步就是执行本地 Hook 程序的授权边界；Hook 命令本身不再经过 Agent 的
PermissionResolver。`command` 必须是 argv 数组，系统以 `shell=False` 执行，并把事件
JSON 写到 stdin。

Hook 可不输出内容，或在 stdout 输出一个 JSON 对象：

```json
{
  "decision": "allow",
  "reason": "optional explanation",
  "updated_input": {"path": "safe/path.txt"},
  "additional_context": "context visible to the next agent call"
}
```

- 退出码 `0`：正常；stdout 为空等同 allow。
- 退出码 `2`：明确 deny，stderr 作为原因。
- 其他退出码、超时、非法 JSON：记入 `hook_error`，当前执行继续。
- `matcher` 使用大小写敏感 glob，匹配工具名，多个用 `|` 分开（`edit|write`）；省略时匹配全部。
  工具事件的 matcher 里若有一段不可能匹配任何工具（如写成 `Bash`），文件按无效处理：
  一个永远不触发的保护比没有保护更糟。没有工具或子 Agent 的事件忽略 matcher。
- `updated_input` 目前只在 `pre_tool_use` 生效；`additional_context` 对
  所有事件生效。

### 仓库自带的 Hook

`ProjectHooks`（`application/composition/project_hooks.py`）读工作区里的 `.wright/hooks.json`、
`.claude/settings.json` 和 `.claude/settings.local.json`。它们在沙箱外运行仓库选的命令，所以用户批准后才注册。

- **按项目整组问一次**：同一仓库的 Hook 常常互相配合，逐个批准没有意义。答案存在 `~/.wright/hook_trust.json`，
  按项目根目录记录，worktree 共用；Agent 不能写这个文件，文件读不出来时等于没有批准。
- **内容变了重新问**：指纹取自文件里的 `hooks` 部分，不含其他设置，也不取 Wright 解析后的结果，
  所以改模型或升级 Wright 不会重新询问。Hook 指向的脚本不在指纹里，和项目 MCP 服务器一样。
- **读不了的不拦会话**：仓库的文件不归用户修，所以无效的文件和不能运行的 Hook 只列出来，其余照常。
  用户自己指定的文件仍是 fail closed。`disableAllHooks: true` 让仓库的 Hook 全部停用。
  已经由 `hooks.config` 指定的那个文件不会再跑一遍。
- **当场生效**：批准后注册到当前会话，并补跑它们的 `session_start`；拒绝后立即注销。
- **没人回答时**：`wright -p` 不运行它们，并在日志里说明怎么批准。`hooks.trust_project`
  （`WRIGHT_TRUST_PROJECT_HOOKS`，只能由用户设置）对所有项目免询问，明确的拒绝仍然优先。

### 在设置页查看

网页能写 Hook 就等于网页能在本机执行命令，所以设置页只能查看，修改仍然编辑文件。

- **什么时候生效**：会话打开时读一次文件，之后一直用那一份（`LifecycleManager.loaded_hooks`）。
  改文件或点“重新加载并校验”都不会改变已打开的会话，页面会说明有几个会话还在用之前加载的 Hook。
  文件里只写命令行，命令指向的脚本每次运行都读磁盘上的当前内容。
- **校验**：和打开会话用同一个 `read_hook_config`，只解析，不执行。错误带 `error.hooks_*` 代码，写明位置。
  文件无效时，新会话无法打开。
- **在编辑器中打开**：路径只来自 `--hooks-config` 或 `hooks.config`，请求里不带路径。
  有些系统的“打开”会直接运行文件，所以只打开已存在的 `.json` 文件，链接指向的文件也要是 `.json`。
- **最近执行记录**：从本项目最新的 20 个 trace 的末尾 512 KB 里读 `hook_result` 和 `hook_error`，最多 30 条。
  只取时间、事件、名称、结果、耗时（`duration_ms`）和原因，遮盖凭据后截断；不返回改写后的参数和附加上下文。

## Claude Code 格式的 Hook

插件的 `hooks/hooks.json`、`plugin.json` 的 `hooks`，以及用户用 `hooks.config` 或 `--hooks-config` 指定的文件
都可以用这种格式。用户的文件按事件名区分格式，两种可以混用，所以能直接指向 `~/.claude/settings.json`。
其中 Wright 没有、也不起保护作用的事件（如 `Notification`）跳过；其余不能运行的 Hook 使文件无效。
由下面几部分处理：

- `domain/model/claude_hooks.py`：解析、matcher 和 `if` 规则。不支持的事件和类型记入 `unsupported_hooks`，在插件列表里显示，不静默忽略。
- `infrastructure/lifecycle/claude_protocol.py`：双向翻译。工具名和参数译成对方的词汇，回答译成 `HookDecision`。
  `git_push` 和 `create_pull_request` 显示为 `Bash` 命令，这样拦截推送的 Hook 不会漏掉。
  Hook 改写了无法对应回来的参数时，按出错处理，不会当成同意。`if` 规则看不懂时照常运行 Hook。
- `infrastructure/lifecycle/hook_process.py`：运行程序。第一行输出 `{"async": true}` 时转入后台。
- `infrastructure/lifecycle/claude_transcript.py`：`transcript_path` 指向的 JSONL 副本，写在
  `~/.wright/cache/hook-transcripts/`，会话关闭时删除。

`permissionDecision` 只影响询问这一步：`ask` 先于允许规则和模式，`allow` 排在限制、推送、Git 控制文件和沙箱联网之后，且只在会话范围内有效。

## 与 Verifier 的区别

Verifier 默认只做确定性收口检查：计划是否完成、本轮工具是否结束、声称写入的
文件是否还在磁盘上。它在模型已经流式打出候选回答之后运行，只决定 agent
循环能不能停，不负责「审一遍文案再显示」。`agent_stop` Hook 是项目扩展点，
例如跑固定测试或组织规则。二者都能拒绝候选完成。
