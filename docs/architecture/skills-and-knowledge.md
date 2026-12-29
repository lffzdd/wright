# Skills 与知识检索

Agent 有两样按需能力：磁盘上的领域流程（Skill），以及可选的只读检索
（`knowledge_search`）。Skill 不是系统指令，正文不写进冻结的 system prompt。

下面几件事不是同一个状态：

| 问题 | 所有者 |
|---|---|
| 工具是否已注册、是否允许执行 | 组合根注册的工具 + `PermissionResolver` |
| 工具 schema 当前是否向模型暴露 | 当轮 `encode_tools` 快照；延迟工具只有名字或占位，完整 schema 在 `tool_search` 结果里 |
| MCP 是否已连接、工具是否已发现 | `McpManager.start()`（启动时并行连接，单个 server 超时只记失败） |
| 技能正文是否留在历史里 | transcript 里的 `load_skill` 结果 |
| 技能正文是否在当前模型请求里 | `ContextBuilder` 投影；`retention=instruction` 不被折叠 |

`defer_to_model` 只推迟 **schema 暴露**。它不推迟注册、权限或 MCP 连接。
MCP 工具在 `McpManager.start()` 时已经连接并发现；随后用 `defer_to_model=True`
让它们在请求里只有名字（OpenAI、Claude）或占位（名称和一句描述），模型经 `tool_search` 拿到完整
schema 后按名称直接调用；超过占位上限的部分（MCP 工具优先）经 `call_tool` 调用
（见 [native-tool-calling.md](native-tool-calling.md)）。

## 调用链

```text
磁盘 SKILL.md
  storage/skills.py          解析、路径校验、单技能故障隔离
  SkillRegistry              缓存、指纹失效、项目目录优先、扫描诊断打日志
        │
根 Agent 组合
  resident_skill_tools       注册 load_skill（不 defer）
  tools_for_role             load_skill 只声明 root，子 Agent / durable run 拿不到
        │
会话的第一次模型请求
  AgentPromptManager         读一次目录并固定下来；有技能才暴露 load_skill
  render_system_prompt       目录作为系统提示的 "# Skills" 一节
每一轮模型请求
  encode_tools               本轮 schema / 名称快照
  ContextBuilder             丢掉历史里的旧目录消息，保留指令类工具结果
        │
load_skill
  读当前文件，把正文快照写入 tool_result
  结果带 retention=instruction 与 retention_key
  相对路径以 skill_root 为基准；不预读资源，不执行脚本
```

人在网页的 Skills 页面管理技能文件，走 `application/workspace/skill_files.py`：按原文读写
整个 `SKILL.md`，所以页面不认识的 frontmatter 字段不会丢，加载失败的文件也能打开修好。
写入前先解析一遍，不合格就不落盘；保存要带打开时的 `revision`，磁盘上已变则拒绝（409）。
内置技能、插件技能和下面的共用技能只读。模型没有对应的工具。

项目的 `.claude` 和 `.agents` 里的技能、命令和子 Agent 由 `storage/shared_folders.py` 读取，复用插件的宽松解析（`plugin_files.py`），但不加前缀。
优先级在 `.wright` 之后、用户目录之前。这两个文件夹可以链接到项目里的另一个文件夹，不能链接到项目外。里面的钩子和设置不读，因为那会运行用户没为 Wright 批准过的程序。

`tool_search` 只发现被 `defer_to_model` 标出的工具。技能不走这条路：
目录直接给出 id 和用途，`load_skill` 在有技能时属于当轮 schema。

## 目录契约：会话内固定，加载时实时校验

目录在 Agent 第一次请求模型时从 `SkillRegistry` 读一次，作为系统提示的
`# Skills` 一节，之后整个会话不变。系统提示和工具列表因此每轮相同，
厂商的提示缓存可以一直命中。具体来说：

- 启动、恢复、继续运行看到的都是那一刻磁盘上的目录；
- 会话中途增删技能、改描述、在设置里开关技能，都不改这个会话的目录，
  下一个会话（或恢复会话）才看到新目录；
- `load_skill` 每次都读当前文件并检查开关：中途被删掉或关掉的技能会被拒绝，
  正文改过的技能加载到的是新正文；
- 目录不写入 transcript；旧 checkpoint 里作为 user 消息写入的 `<skill-catalog>`
  会从请求投影中省略；
- 会话开始时没有启用的技能，就不写这一节，也不把 `load_skill` 放进 schema；
- 超 2500 字符时只截描述，不丢掉 id。

目录不写入 checkpoint。

已加载正文是调用当时的快照，存在那条 tool result 里。目录更新不会改写
已经加载的正文；文件变了要再调一次 `load_skill`。

## 正文保留

`load_skill` 的结果带 `retention=instruction` 和 `retention_key=skill:<id>`。
压缩器只认这个标记，不按工具名开特例。

- 同一个 key 只保留最新一份完整正文；更早的副本可以标成 superseded。
- 最新正文不会被换成 “folded” 占位。
- 折叠只发生在请求投影上，不改 transcript。
- 把可折叠结果都收掉之后仍然超过预算时，请求失败，并说明必需的指令内容
  放不进预算、没有被占位符替换。不会假装正文还在上下文里。
- 重复加载产生新的 tool result。恢复会话时，正文随 transcript 回来，
  目录按当前磁盘重建；`tool_search` 返回的 schema 同样随 transcript 回来。

Checkpoint 不另存一份技能正文。没有 `retention` 的工具结果按普通结果折叠，
不会补成技能指令。

## 格式

解析使用只接受安全类型的 YAML，并拒绝重复键。

| 字段 | 行为 |
|---|---|
| `name` | 必填，必须与目录名相同：1–64 字符，小写字母、数字和单个连字符 |
| `description` | 必填，最多 1024 字符，进入目录 |
| `allowed-tools` | 唯一的建议字段。空格分隔字符串或 YAML 字符串序列，归一成同一个内部列表 |
| `license` / `compatibility` / `metadata` | 只作为元数据返回，不参与权限或工具暴露。`metadata` 可以嵌套 |
| 其他未知键 | 保留为 extra 元数据，没有行为 |

`allowed-tools` 不会绕过 `PermissionResolver`，也不会增删工具清单。
正文里的 `scripts/`、`references/`、`assets/` 相对 `skill_root`（SKILL.md
所在目录的绝对路径）。模型用现有文件或命令工具按需读取；加载器不预读、
不执行脚本。

资源上限：文件 256KB，正文 100000 字符，描述 1024 字符。超出时错误里带
当前长度和上限。一个技能编码错误、YAML 损坏、读失败或扫描时消失，只变成
该技能的诊断并写入日志；其余技能继续可用。

项目目录 `{project}/.wright/skills/` 优先于 `~/.wright/skills/`。同名技能
加载到的是胜出那一份自己的 `skill_root`。

## 所有权

| 状态 | 所有者 |
|---|---|
| 文件、解析、扫描错误 | `infrastructure/storage/skills.py` |
| 发现、优先级、缓存失效 | `SkillRegistry` |
| 目录是否出现在本轮请求 | `AgentPromptManager` + 当轮 schema |
| 已加载正文 | transcript 中的 tool result |
| 请求里是否仍有全文 | `ContextBuilder` / `ContextCompactor` |
| 已找到的延迟工具 schema | transcript 中的 `tool_search` 结果 |
| 计划 | `Session.plan_manager` |
| 跨会话事实 | Memory |

## knowledge_search

默认关闭（`knowledge.enabled`）。关闭时工具不进工具集，避免每个新会话都被一个
用不上的检索工具占位。开启后不需要另装任何东西。作品可以自己装上这块积木，并只查
选定的资料，见 [作品](works.md#查哪些资料)。

**有哪些资料。** 分两份：本项目的，和所有项目共用的。每份由三类来源组成：

- 路径，直接读取原处的文件：设置里的 `knowledge.paths`（默认 `docs` 和 `README.md`，
  相对项目根解析，解析到项目外的条目被忽略，所以这个设置可以写在项目的 settings.json
  里），以及用户自己添加的文件和文件夹，后者可以在项目外。
- 上传的文件：副本放在 `files/`，来源写作 `upload:NAME`。
- 网页：`web_page.fetch_page` 取这一页，去掉导航和脚本后存为文本，不跟进链接。
  地址由用户给出，所以可以是内网；但网站跳转到另一个主机时，新主机必须是公网地址。

用户添加和移除的记录在 `sources.json`。移除设置里的条目不改设置，只记为排除；路径
来源移除时不动原文件，上传和网页会删掉副本。

任何 UTF-8 文本文件都算；PDF 经 `pypdf`、Word 直接解析 zip 里的 XML、HTML 去掉标签
后取出文本（文件最大 30 MB，PDF 最多 500 页）。跳过其他二进制、超过 1 MB 的文本文件、
隐藏文件夹和 `node_modules`、`dist`、`.venv` 这类目录，一份最多 5000 个文件。跳过的
文件连同原因、大小和修改时间一起记下，没变就不再打开。

**怎么切块。** `chunking.chunk_document` 按文件结构切：Markdown 按标题（代码块里的
`#` 不算），Python 用 `ast` 按顶层语句（带装饰器和紧贴上方的注释），其他代码按
"空行后顶格的一行"切顶层块，其余按段落。相邻的小块拼到 1200 字符以内；更大的块按行
切成相互重叠约 150 字符的窗口，单行超长才按字符切。每段都是整行，所以起始行号准确
（PDF 的文本不是源文件的行，不带行号）。

**索引在哪、怎么更新。** 本项目的索引是 `~/.wright/projects/<id>/knowledge.sqlite3`，
资料在旁边的 `knowledge/`；共用的都在 `~/.wright/knowledge/`。索引只是缓存，表结构变了
就删掉重建。会话里的知识库用 `watchfiles` 监听来源：同一组路径在整个进程里只有一个
监听线程，由各会话共享（弱引用，会话没了就不再通知）。检索前只在看到改动后才检查
文件，另外每 5 分钟兜底全量检查一次；监听起不来或中途停止时，退回到最多每 10 秒检查
一次。检查是增量的：大小和 mtime 没变的跳过；变了的先比内容哈希，内容真的变了才重新
切块；不在了的移出索引。

启动时不建索引。设置页一打开，或资料有增减，就由 `IndexJobs` 在后台建，每个索引同时
只有一个任务。检索会等正在进行的任务最多 20 秒，之后用已有的部分回答，并在 `note`
里说明还没处理完。

**怎么检索。** 文本先按 `domain/policy/memory/lexical.py` 切成词（中文、日文、韩文按
相邻两字切，标识符拆开，英文取词干），再存进 FTS5。查询切法相同，用 OR 连起来按 BM25
排序，所以问句不必和原文逐字相同；没有命中时退回 `LIKE`，词的一部分也能找到。

**向量。** 设置 `knowledge.embedding_model`（`provider/model`，如
`siliconflow/BAAI/bge-m3`）后检索变成混合检索：建索引时按每批 32 段请求嵌入，
检索时把关键词和向量两份排名用 RRF（k=60）合并，两份资料的排名也这样合并；命中的
`methods` 记下是哪种方式找到的。每个文档记着向量来自哪个模型，换模型后逐个重算，中断了
接着做。模型经
`ModelRouter.route()` 取地址和 Key，只接受 OpenAI 风格的 `/embeddings` 端点和 API Key
（Messages 协议和登录令牌不行）。这个设置不是 project_safe：它会把文档内容发给
服务商，克隆来的仓库不能替用户打开它。

模型列表把嵌入和 rerank 模型与对话模型分开存（`ListedModels.embedding` /
`rerank`），只在知识库设置里提供，不进对话模型菜单；路由时写成 `provider/model`。

**Rerank。** 设置 `knowledge.rerank_model`（如 `siliconflow/BAAI/bge-reranker-v2-m3`）
后，合并排名最靠前的 20 个候选交给 OpenAI 风格的 `/rerank` 端点重排，命中分数换成
rerank 模型给的相关度；它没打分的候选排在后面。失败时和嵌入一样暂停 5 分钟，保持
合并后的排序并在 `note` 里说明。同样不是 project_safe。

**嵌入失败时。** 设置了但用不了（没 Key、服务商不认识）时只用关键词，工具结果的
`note` 说明原因。嵌入 API 出错时向量暂停 5 分钟，期间只用关键词；这段时间新索引的
文档没有向量，API 恢复后只补这些。有文档缺向量时不做向量检索，避免只在有向量的
那部分文档里排名。

**设置页和命令行。** 都经 `KnowledgeLibrary` 添加、移除、重建和试搜。每个来源显示状态和
原因，文件夹里有哪些文档、哪些文件没有加入，由 `GET …/knowledge/sources/files` 单独读取，
因为列表很长，而状态在建索引时每秒读一次。命令是 `wright knowledge`。

**权限。** 一律声明 `internal_read`，不需要审批。选择嵌入或重排模型时，页面写明内容会
发给哪家厂商，这个选择就是同意；每次检索再问一遍没有新信息。因为它们不是
project_safe，克隆来的仓库做不了这个选择。

检索结果带文件路径和起始行号（PDF 带页码），正文包在 `<untrusted-knowledge>` 里，并有"未经验证"的
警告。`top_k` 限制 1..10，单条正文截断 2000 字符，总输出 8000 字符。

## 子 Agent 与 durable run

- **knowledge_search 不延迟暴露。** 只给占位时，真实模型不去查它的说明，直接用
  `grep` 翻文件；而且单为它一个就要带上 `tool_search` 和 `call_tool`，比完整说明还占地方。
- **knowledge_search 给子 Agent，也给 durable run。** 它只读，没有跨会话副作用。只有
  用户打开了知识库，或给作品装上了这块积木，运行里才有它；接上嵌入模型后每次搜索
  只多一次很小的调用，不值得让到点开始的作品查不了资料。
- **`load_skill` 不给子 Agent，也不给 durable run。** 子 Agent 的契约是自包含任务；
  父 Agent 应在 spawn 描述里写清流程。durable run 把步骤写进调度 prompt，避免
  用步数去发现和展开 skill。两者都没有技能目录。

每个工具在 `Tool.roles` 上声明可以给哪些角色，由 `tools_for_role` 执行
（见 [Multi-Agent 控制面](multiagent-control-plane.md#谁拿到哪些工具)）。
默认只有 root：新工具不写声明就不会进子 Agent 或 durable run。共享的基础
工具（文件、shell、计划、网络、MCP）和 `knowledge_search`
声明 `ALL_ROLES`；`load_skill` 不声明，所以只留在 root。

## 有意没做的事

- **不给模型 `create_skill` / `update_skill`。** Skill 由人维护。让模型自动沉淀
  流程会和 Memory 抢职责：Memory 存“跨会话为真的事实”，Skill 存“完成某类
  任务的做法”。自动写入会把一次性对话习惯写进仓库级流程。
- **`allowed-tools` 只是提示，不动态增删工具集，也不授权。** 文件里的 `allowed_tools` 会拒绝加载。
- **不把 Skills 塞进 Memory。** 召回的是事实，展开的是流程；两者的失效策略、
  注入时机和所有权都不同。
- **只检索，不生成答案。** 结果交给模型自己判断和引用。
- **不把 skill 正文复制进 checkpoint 的独立字段。** 正文在 transcript 的
  tool result 里；请求投影从那里保留最新全文。
- **不做按任务检索技能。** 当前规模下，目录给出全部 id；超预算只截描述。
- **不把技能发现塞进 `tool_search`。** 目录和常驻 `load_skill` 是同一条路径。

## 插件

插件把技能、子 Agent、MCP 服务器和钩子放在一个文件夹里，沿用 Claude Code 的目录结构。

- `infrastructure/config/plugin_list.py` 管 `~/.wright/plugins/installed.json`；`storage/plugins.py` 负责下载、安装和 `PluginLibrary`；`storage/plugin_files.py` 读文件夹。
- 插件市场由 `storage/marketplaces.py` 管：名单在 `plugins/marketplaces.json`（没有这个文件时只有官方市场），每个市场的仓库整份存在 `plugins/marketplaces/<名称>`，因为列表常常自带插件。读列表不联网；超过一天由页面或命令触发更新，更新失败就继续用旧的。官方市场另外下载安装次数，只用来排序。
- 从市场安装时用本地这份列表；更新插件时，列表超过 60 秒就先更新。列表里的文字和链接由别人写，只取需要的几种值，网站链接只收 `https://`。知名市场的名称（`_WELL_KNOWN`）只能由对应的仓库使用。清单指向某个仓库时，那个仓库就是插件本身，不再读它自己的清单，否则列出自己的仓库会没完没了。
- 也读 Codex 的清单（`.agents/plugins/marketplace.json`，插件文件夹写成 `{"source": "local"}`）和 `.codex-plugin/plugin.json`。Codex 的清单只有名称，介绍从插件自己的文件里取。
- 清单不说明插件带了什么。自带的插件读列表时直接看；放在别的仓库的，由页面在它们显示出来时请求（`POST …/marketplaces/{name}/parts`），只下载 `*.md` 和 `*.json`（稀疏检出），结果按清单条目和提交记在 `<名称>.parts.json`。查不到就不显示，不猜。预览用同样的办法，安装时才下载全部文件。读到的详情和数量记在同一处，清单条目、提交和 Wright 版本都没变就直接用；带语言服务器的插件不记详情，因为本机装没装它随时会变。安装不用这份记录，总是重新下载并核对要运行的程序。
- 安装前先下载读一遍（`POST /settings/plugins/preview`，不安装），页面据此列出内容、要运行的程序和不能用的部分。直接点“安装”时，有要运行的程序或有不能用的部分就先问。
- 技能和子 Agent 以 `插件:名称` 出现，MCP 服务器以 `插件-名称` 出现，所以不会替换用户自己写的。
- 只有插件文件用宽松的读法（缺名称、描述里有冒号、Claude Code 的工具名）。放宽的只是写法：工具范围看不懂（如 `disallowedTools`）或一个工具都不剩时，子 Agent 不能启动，不会得到更多工具。
- `PluginLibrary` 按文件时间判断变化，技能随改随用；MCP 服务器和钩子只在会话启动时读取。启用的插件钩子文件损坏时会话不启动，因为钩子可能是一道拦截。
- 安装和更新只下载和读取，不运行插件里的任何东西。会在沙箱外运行的程序（MCP 命令、钩子）要先得到同意；更新时，只有出现新的程序才再问。网页的接口不保存中间状态：先回答 `confirm` 和程序清单，确认时带回清单并重新下载，内容变了就再问一次。
- 整个 `~/.wright/plugins` 和原处使用的文件夹是 `AccessScope.extensions`：可读，任何授权都不能写。它们不进 `shell_fingerprint`，装插件不会让记住的命令失效。
