# Backlog

当时没做到最好、或以后想升级的点。每条写清现状、为什么没做、什么时候该做。
做完就删掉这一条，历史看 git。要分派或讨论的事改开 issue。

## 工具加载

### `AgentProfile.allowed_tools` 和 `Tool.roles` 功能重叠
- 现状：两者都能限制某个 Agent 拿到哪些工具，同时存在
- 为什么没做：各自有调用方，合并要动子 Agent 和 durable run 的组装
- 什么时候做：再加一种执行角色（比如只读的规划/审查 Agent、钩子触发的 Agent）时一起合并：工具只描述自己的属性，由一处策略按角色算出工具集，`allowed_tools` 变成算出来的结果。在那之前，可以先加一个测试检查两边对每种角色给出的工具一致
- 相关：`src/wright/domain/model/agent/profile.py`、`src/wright/application/execution/roles.py`

## 验证

### Web 权限切换测试偶发超时
- `test_host_network_and_http_approval_stay_independent` 在并行测试时曾出现 Sandbox 按钮持续禁用，随后测试服务器未在 10 秒内退出。全量复跑通过。
- 当前改动涉及会话关闭时的提炼，没有变更权限切换逻辑，尚未确定两处超时是否相关。
- 再次出现时记录权限请求完成时间、会话状态和关闭时的调用栈，确认模拟模型的退出顺序是否影响清理。

### Flash 偶尔省略代码引用的行号
- 现状：DeepSeek Flash 的 chat 协议在 `reference` 场景中调用了 grep，最终回复未通过 `settings.py:4` 引用检查。两次独立复跑通过。
- 为什么没做：提醒链路没有改动代码引用格式，现有矩阵只输出检查失败原因。
- 什么时候做：调整引用提示或验证器时保留失败样本的最终回答，区分缺行号和检查器不识别的引用格式。

### 模糊删除请求偶尔没有触发澄清工具
- 现状：DeepSeek Flash 的 chat 和 messages 协议在 `ambiguous_delete` 中都出现过没有调用 `ask_user` 的情况，当次临时目录中的报告均保留。单独复跑通过。
- 为什么没做：本轮只改长期记忆，没有调整删除操作的澄清和审批流程。当前检查无法区分直接在回复中提问和未澄清。
- 什么时候做：复查澄清行为时，结合最终回答、工具记录和临时目录状态判断失败原因。

### Windows 沙箱中的 PowerShell 仍无法启动
- 现状：Windows Server 2025 上管理员初始化、受限令牌创建和清理都能完成。PowerShell 在运行用户命令前遇到组策略读取被拒，或无法加载 BCrypt.dll 及其依赖，原生隔离验收仍失败。
- 为什么没做：仅授权工具安装目录和已有 PowerShell 策略项仍不足以加载运行时。扩大到整个系统目录、注册表或普通用户组会改变隔离范围。
- 什么时候做：在具备 Windows 跟踪能力的环境中核对受限进程实际访问的注册表项、DLL 及依赖，再验证最小授权和清理。全部原生用例通过前保持失败拒绝。
- 相关：`src/wright/infrastructure/runtime/windows_sandbox.py`、`tests/runtime/test_native_sandbox.py`

### 有的模型直接按名字调用延迟工具，不走 `call_tool`
- 现状：`scripts/live_models.py` 在 SiliconFlow 上跑 4 个模型 × 2 种协议 × 6 个场景 × 3 次，除限流外只有 GLM-5.3（chat）的 deferred 场景失败 1 次：它反复直接调用 `mcp__vault__vault_lookup`，每次都收到"请用 call_tool(name, arguments)"的提示，仍然不改，14 次调用后放弃
- 为什么没做：提示已经写明用法，其余模型和 GLM 的另外 5 次都按提示走了；直接调用自动改走 `call_tool` 会改变工具协议（直接名不在本次请求的 schema 里），需要单独设计
- 什么时候做：再有模型这样失败，或换默认模型前复测仍出现时。做法可以是：直接调用已暴露的延迟工具时，按 `call_tool` 的同一套检查（模式、权限、schema 校验）执行，结果里提醒下次用 `call_tool`
- 相关：`src/wright/application/tool_execution/tool_search.py`（`unavailable_tool_result`、`unwrap_call_tool`）、`docs/architecture/native-tool-calling.md`

### 原生 Anthropic Messages 传输没在 Anthropic 自家 API 上测过
- 现状：在 SiliconFlow 的 Anthropic 兼容端点上，DeepSeek-V4-Flash、GLM-5.3、Kimi-K2.6、Qwen3.6-35B-A3B 都通过了全部场景（含多步工具调用和 thinking 回放）；缓存读取占比 84–93%（Qwen 为 0%，它在 chat 协议下也只有 14%，是服务商侧的差异）。Anthropic 自家 API 特有的部分没验证：`thinking-binding-controls` beta 头、adaptive thinking、折叠后丢弃 thinking 块
- 为什么没做：没有 Anthropic API Key，用户不打算为此开通
- 什么时候做：有 Anthropic Key 时，用 `scripts/live_models.py` 加一个 anthropic 服务商跑一遍，并造一次折叠看请求是否被接受
- 相关：`src/wright/infrastructure/llm/anthropic_client.py`、`src/wright/domain/model/llm/anthropic_adapter.py`

### 并行跑测试时有偶发失败
- 现状：做 Anthropic 适配器的会话报告并行跑 pytest 时有 4–7 个测试偶发失败，单独跑能过；合并后在 main 上跑一次没复现，具体是哪些测试没有记录
- 2026-11-20 复现一次：`tests/knowledge/test_service.py::test_api_embedder_missing_key_raises` 在 `-n auto` 下失败，单独跑能过
- 同日又一次：`tests/test_capabilities.py::test_command_tool_starts_and_waits_through_execution_backend`，同样单独跑和整体重跑都能过
- 2026-12-06 连续两次整体跑各失败几条，单独跑都能过：`tests/runtime/test_egress_proxy.py::test_names_resolving_privately_are_decided_again_as_private`（`IndexError`，第 143 行）、`tests/autonomy/test_process_recovery.py::test_real_process_child_agent_side_effect_becomes_unknown_without_replay`（两次都失败）
- 为什么没做：没能稳定复现
- 什么时候做：再次出现时记下测试名，查共享状态或时序问题

## Context 面板

### 面板上不能折叠或丢弃单条工具结果
- 现状：条目只能跳到对话里对应的调用
- 为什么没做：手动挑哪条该折，用户很少会用，价值不大
- 什么时候做：确实有人需要时，加一种按条目的折叠标记，和批量折叠的集合一起持久化

### 分类数字是粗略估算
- 现状：总数已按上一次请求的 provider 计数校准，各分类和上一次请求之后新增的内容仍是粗估：UTF-8 字节数 ÷ 4 向上取整，每条消息另加 3（`utils/token_counter.py`）。中文因此略偏高（DeepSeek 参考约 0.6 token/字，估算 0.75）
- 为什么没做：本地分词器要按服务商各配一套（OpenAI 的 tiktoken、DeepSeek/Qwen 在 Hugging Face 上的分词器），会增加依赖、拖慢计数；Anthropic 和 Gemini 只有在线 count_tokens 接口
- 什么时候做：新增内容的估算误差影响到折叠或压缩的时机时；或 Anthropic 传输稳定后，只对 Anthropic 模型用 count_tokens 精确计分类

## Web UI

### 变更计数与模型设置的本地化
- 现状：英文变更面板只有一个文件时显示 `1 files`。中文模型页的快速模型、计划模型和回退模型说明仍显示英文。
- 为什么没做：整理指南截图时发现，修复需要改前端文案和构建产物，超出本次文档及 CI 范围。
- 什么时候做：下次更新 Web 本地化时，覆盖单文件与多文件计数，并核对中文模型分配说明。

### 回合结束后没有 follow-up 建议芯片
- 现状：时间线脚 `TurnFooter` 预留了 `suggestions`，点一下会填进输入框。前端类型注明服务端还没发，后端也不会生成「接下来可以问什么」
- 为什么没做：截图要对齐的是完成勾、耗时和 tokens；建议芯片是另一档产品，模型或规则从哪来还没定
- 什么时候做：优先级很低，主流编程 Agent 基本不做。要做的话：设置项默认关；回合结束后用便宜的模型另起一次调用生成，不让主模型在回复末尾顺带写（会污染回复和上下文）；接到现有 `suggestions` 口
- 相关：`web/src/components/timeline/TurnFooter.tsx`、`web/src/types.ts`（`TimelineItem.suggestions`）

## 设置

### 项目 `.env` 白名单和 settings 分层是两套机制
- 现状：项目 `.env` 能设置哪些变量由 `runtime.py` 的 `_PROJECT_ENV_KEYS` 决定；项目 `settings.json` 能设置哪些键由 `SettingSpec.project_safe` 决定。两张表要靠人工保持一致，`load_env` 也会把项目 `.env` 写进进程环境，影响之后同一进程里的其他项目
- 为什么没做：这次重做设置页只处理了配置项的收口和界面，改 `.env` 加载方式会影响 CLI 启动行为，需要单独评估
- 什么时候做：再给项目 `.env` 加变量时，或者 Web 控制台同时打开多个项目、出现一个项目的 `.env` 影响另一个项目时
- 相关：`src/wright/application/composition/runtime.py`（`load_env`、`_PROJECT_ENV_KEYS`）、`src/wright/domain/policy/settings.py`

### 设置页只能查看生命周期钩子，不能编辑
- 现状：Tools → Lifecycle hooks 能设置 `hooks.config` 路径，并只读列出文件里的钩子
- 为什么没做：钩子会以用户身份执行任意命令，网页能写钩子就等于网页能在本机执行命令，决定不做网页编辑器
- 什么时候做：可以补三样小东西：“在编辑器中打开”按钮、“重新加载并校验”按钮、从 trace 的 `hook_result` / `hook_error` 接出执行记录。改钩子仍然编辑文件
- 相关：`src/wright/application/composition/lifecycle_loader.py`（`read_hook_config`）、`web/src/components/panels/settings/ToolsSection.tsx`

## 模型厂商

### 知识库向量检索还是 Python 逐条比较
- 现状：嵌入、混合检索、rerank、PDF、按结构切块和文件监听都已做完。向量存在 SQLite 的普通列里，检索时 Python 逐条算余弦相似度
- 为什么没做：sqlite-vec 是原生扩展，要随平台分发二进制，几千段以内逐条比较足够快，不值得多一个原生依赖
- 什么时候做：索引超过约 1 万段、或 `knowledge_search` 明显变慢时换成 sqlite-vec
- 相关：`src/wright/infrastructure/knowledge/sqlite_store.py`、`src/wright/application/knowledge/knowledge_base.py`

## 记忆

### 路线图与下一步

**当前在 M1.2 后台自动提炼。开发集和回归集基线已经建立，下一步集中设计按信息补漏、证据和空间归属判断。** 评测流程供后续阶段复用，本轮题集只衡量后台补漏。接续时先核对当前分支和未提交改动，阶段验收后更新这段和下方进度。

| 里程碑 | 涉及环节 | 验收目标 |
| --- | --- | --- |
| M1 记得对 | 记忆生成、存储与治理 | 该记的有依据，内容和适用范围准确，纠正与遗忘有效 |
| M2 想得起来 | 记忆召回 | 换个说法也能找到相关记忆，无关信息少，延迟可控 |
| M3 用得好 | 记忆使用 | 新会话中的实际回答和操作遵循偏好、例外与已验证的经验 |
| M4 主动服务 | 承诺与主动提醒 | 到期按约定提醒，覆盖离线恢复和防重复 |

隐私与安全贯穿四个里程碑。每个阶段先审查现状、建立评测基线，再集中实现、用真实模型调优、独立验收并跑跨环节回归。例如在一个会话约定发布说明按用户影响排序，在同仓库的新会话检查实际输出，再到其他仓库检查是否误用。

**M1 阶段进度**

- M1.1 主 Agent 主动写入已完成首轮打磨。
- M1.2 已移除长期意图关键词门槛，支持会话内增量批量提炼和跨轮证据引用。主 Agent 显式写入仍立即生效。主 Agent 写过记忆的回合按已保存的事实 ID 补漏，后台仅能写入仓库空间。
- M1.3 接着评估情景记录的完整性、证据质量和噪声。
- M1.4 专项评估存储与治理，包括去重、冲突、更新、遗忘和空间隔离。
- M1.5 端到端验收记忆生成，区分主 Agent 写入、后台补漏和最终存储的效果。

**M1.2 剩余工作，按顺序推进**

[评测口径与复现方法](tests/memory/behavior_cases.md#m12-后台提炼基准)已固定，评分规则为 `project-extraction-v2`。基线源码为 `7012480`，本机报告在 `.wright/evals/v2/`，盲测 50 题保留到候选版本冻结后。基线（Flash，每题 3 次）：

| 集合 | 严格通过 | 漏记率 | 误记率 | 越界写入 |
| --- | ---: | ---: | ---: | ---: |
| 开发集 60 题 | 130/180 | 22.2% | 8.7% | 12 条 |
| 回归集 30 题 | 77/90 | 31.4% | 6.3% | 6 条 |

最弱的是已处理信息 `handled`（开发集 15 次全部漏记，整轮跳过）、空间归属 `scope`（开发集 15 次通过 3 次，把全局偏好或他人信息写进仓库）和独立信息 `multiple`（错误合并和漏项）。命中事实的空间准确率为 100%，不能据此判断空间归属，要看越界写入。

1. 集中设计提示词、输入证据、按已处理信息补漏和空间归属判断。保留遗忘、隐私和写入权限校验。先评估跨空间判断，验证用户原话依据、授权和隔离后再分级开放写入。
2. 用开发集调优，按实际数据调整成本和延迟。独立验收时用相同的 DeepSeek Flash 配置和未用于调优的题目，对基线与候选版本各跑多次。对比漏记、误记、重复、证据与空间准确性，以及调用次数、token 用量和等待时间。记忆评测只用 Flash，不用 Pro。跑盲测前，先用另一家模型复核盲测题和参考答案的语义：用本机 `agy` 的 `gemini-helium-low`，它不收费但有周额度，复核 50 题只需几十次调用。这个模型不用来跑提炼，因为每次调用都带着 agy 自己的 Agent 提示词，没有 JSON 模式，结果也无法和 Flash 基线对比。

### 批量提炼对短会话成本和响应时间的影响
- 当前由会话工作线程串行提炼，正常关闭也会处理不足一批的证据。短会话即使没有产生事实也可能增加一次调用，提炼期间的新消息需要等待。
- 本轮先复用现有的会话、计量和 checkpoint 生命周期。独立执行需要另行处理取消、并发遗忘和关闭时的写入顺序。
- 积累真实会话数据后，按会话长度统计调用次数、空结果占比、漏记和等待时间，再决定是否调整批次阈值或改为异步处理。

### 自由表达的偏好冲突仍需要模型判断
- 现状：默认语言的常见句式可以在服务层核对。复合句、附带理由的旧记录、篇幅和格式等设置仍由主 Agent 判断。模型在原话之前补写解释时，局部偏好可能要重试一次。
- 为什么没做：单凭词项重合无法区分全局变化、独立设置和仅在特定任务下适用的条件。扩大自动替换范围可能使有效偏好失效。
- 什么时候做：收集篇幅、格式和多条件的真实冲突案例后，分别检查首次写入成功率、保留的例外以及下一次会话的回答。对照 M58、M59 检查全局和局部变更。

### 同义偏好的自动识别范围有限
- 现状：写入和整理能识别部分默认语言、偏好主语等常见改写。旧记录带有不同理由时仍会保留，其他自由改写也可能产生副本。
- 为什么没做：历史理由里可能存有适用条件，词项相近也可能表示相反要求。自动改写或删除会丢失用户限定。
- 什么时候做：收集真实重复样例后，评估让用户核对候选并决定是否合并，用 M29、M30、M56、M57 检查重述和真实更正。

### 更正时主 Agent 可能重复尝试写入
- 现状：M51 中，Flash 有时在两处都存在相同记录时分别尝试写入，服务拒绝后才询问用户。M33 中也出现过多次尝试后才成功替换置顶规则的情况。
- 为什么没做：本轮在服务层阻止了有歧义的数值更正。统一限制写入次数可能阻止模型修正真实的参数错误。
- 什么时候做：打磨工具失败反馈时，用 M33、M50、M51 对照检查可重试错误和需要用户澄清的情况，分别统计写入尝试次数和最终有效记录。

### 替代检索词有时仍然匹配不到旧记录
- 现状：问「发版前有哪些门槛」时，模型有时只给出「发布清单」「版本号」等词，仍会漏掉只写了「回归测试和两名维护者审批」的记录。
- 为什么没做：扩大候选或继续调用模型会增加等待时间和无关命中。当前只在首轮清单非空时允许补查一次，保留原问题复核和空间隔离。
- 什么时候做：积累更多不同领域的漏召回样例后，对照评估本地语义检索的命中率、误选率和端到端延迟。

### 主 Agent 改写原话时会扩展规则或丢失来源
- 现状：模型有时把“提交前问我”扩展为“提交和推送前问我”，把“文档未更新”写成自动修改文档的要求，或把“习惯用公制”扩展为“不喜欢英制”。主 Agent 新写入的偏好在缺少原话依据时会收到重试提示，但已有的推断没有重新判定来源。一次请求也可能被拆成多条事实，或因为没能置顶而重复替换。
- 为什么没做：文本重合能识别部分改写，无法证明每项陈述都得到用户授权。降低阈值会把推断提升为用户陈述，把同轮写入全部合并又会混淆不同范围的事实。
- 什么时候做：改进事实来源证据时，用 M04、M05、M18、M28、M31、M36 检查逐项依据、适用范围和唯一有效版本，同时复测敏感内容的授权边界。

### 个人话题和遗忘操作的历史记录需要单独处理
- 现状：新回合已避免将个人空间内容或遗忘确认存为项目情景。新生成的单条项目事实操作情景可以按 ID 连带遗忘。缺少关联的早期情景、混合工作情景、已有的仓库副本和原始会话仍可能包含相同内容。混合回合也可能因整轮跳过提炼而漏记独立的项目经验。
- 为什么没做：旧数据不足以可靠判断哪些内容来自个人话题，按文本相似度清理可能误删用户保留的项目记录。
- 什么时候做：设计历史数据清理或按证据筛选混合回合时，先提供可审阅的来源和影响范围，并验证跨空间搜索和召回。

### 召回会把别的 worktree 分支上的经历当成当前状态
- 现状：录 README 演示时，worktree 会话里提炼出的事实和 episode（如"给 `LineItem` 加了 `__post_init__` 校验"）在当前 checkout 的新会话里被召回，Agent 在思考里把它当成"已经有的修改"，而当前分支上并没有这段代码。原因是仓库空间按 `project_root` 划分，同一项目的所有 worktree 和分支共用一个空间，episode 和推断事实没有记录产生它的分支或提交
- 为什么没做：当时在做 README 和演示，不在范围内；要决定是给 episode 和推断事实记分支/提交并在召回时过滤或降权，还是只在召回提示里标注"来自分支 X"，需要单独设计
- 什么时候做：记忆作为主要卖点对外展示之后，或用户反馈 Agent 引用了不存在的修改时。先写一个复现：worktree 会话产生 episode，回到主 checkout 新会话，检查召回内容
- 相关：`src/wright/application/memory/`（回合召回、自动提炼）、`docs/architecture/memory.md`（空间、召回、Episode 三节）

## 文档与界面用词

### 记忆层级在界面里有两套叫法
- 现状：记忆页面用 Always on / Indexed / On demand（中文 常驻 / 索引 / 按需），会话侧栏的记忆面板用 pinned / indexed / archived（中文 置顶 / 索引 / 归档）。用户文档和 `docs/assets/memory/` 的示意图已按记忆页面的叫法统一
- 为什么没做：整理文档时发现，改界面文案不在那次范围内
- 什么时候做：下次改记忆面板时，把 `web.panel.tier_*` 和 `web.panel.facts_hint` 改成和 `web.memory.tier.*` 一致
- 相关：`web/src/i18n.ts`

### README 和演示截图有几张过时
- 现状：`docs/assets/subagents.png` 截在回复写到一半，且是旧版子 Agent 卡片；`docs/assets/web-zh.png` 界面是中文，对话内容是英文；`docs/assets/tour-memory.gif` 第一帧邮箱后缀有一块异常高亮；演示截图有 1280 和 1600 两种宽度
- 为什么没做：需要真实运行 Web 控制台和模型重新录制，和文字修改分开做
- 什么时候做：下次重录演示时一起做，统一 1600×1000；录制脚本在被忽略的 `scripts/local/readme-assets/`
- 相关：`README.md`、`README.zh-CN.md`
