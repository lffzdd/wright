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

### 有的模型直接按名字调用延迟工具，不走 `call_tool`
- 现状：`scripts/live_models.py` 在 SiliconFlow 上跑 4 个模型 × 2 种协议 × 6 个场景 × 3 次，除限流外只有 GLM-5.3（chat）的 deferred 场景失败 1 次：它反复直接调用 `mcp__vault__vault_lookup`，每次都收到"请用 call_tool(name, arguments)"的提示，仍然不改，14 次调用后放弃
- 为什么没做：提示已经写明用法，其余模型和 GLM 的另外 5 次都按提示走了；直接调用自动改走 `call_tool` 会改变工具协议（直接名不在本次请求的 schema 里），需要单独设计
- 什么时候做：再有模型这样失败，或换默认模型前复测仍出现时。做法可以是：直接调用已暴露的延迟工具时，按 `call_tool` 的同一套检查（模式、权限、schema 校验）执行，结果里提醒下次用 `call_tool`
- 相关：`src/wright/application/tool_execution/tool_search.py`（`unavailable_tool_result`、`unwrap_call_tool`）、`docs/native-tool-calling.md`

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

### 嵌入模型还不能选
- 现状：`knowledge_search` 走外部 RAGChain，它的 embedding 和 reranker 固定调 SiliconFlow，所以只从 SiliconFlow 厂商取 Key（`ModelDirectory.api_key`）。`ApiEmbedder` 和 `KnowledgeService` 已经不读环境变量，但生产代码里还没人用它们。模型列表会把 `embed` 类模型过滤掉
- 为什么没做：没有用得上的地方，加一个选嵌入模型的设置也改不了 RAGChain 调谁
- 什么时候做：用 `KnowledgeService` 替换 RAGChain 时：加 `knowledge.embedding_model`（`provider/model`），composition 用 `ModelRouter.route()` 取地址和模型、用 `ModelDirectory.api_key()` 取 Key 来构造 `ApiEmbedder`；模型列表保留嵌入模型并标上类型，让两个选择器共用一份缓存
- 相关：`application/composition/runtime.py`（`_select_base_tools`）、`infrastructure/llm/model_listing.py`（`_NOT_CHAT`）
