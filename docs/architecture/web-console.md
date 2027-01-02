# Web 控制台

`wright` 默认启动本地 Web 控制台。本文说明它的访问方式、会话的执行目录、产物和界面语言。
前端开发约定见 [web/AGENTS.md](../../web/AGENTS.md)，调度和后台 Run 见
[long-running-autonomy.md](long-running-autonomy.md)。

## 访问

- 只绑定 `127.0.0.1`。默认端口 9744，被占用就依次试到 9753，再不行用任意空闲端口（`web/ports.py`）；`--web-port 0` 直接用任意空闲端口。端口固定，收藏和开着的标签页在重启后才还能用。`--web-capacity` 限制同时活跃的会话数（默认 4）；`--no-open` 不自动打开浏览器。
- 启动时在 URL fragment 里放一个本次启动有效的 bootstrap token，浏览器用它换取 HttpOnly、SameSite 的 cookie，随后从地址栏移除 fragment。
- 登录是签名的，服务器不记（`web/auth.py`），所以重启后仍有效。签名密钥是 `~/.wright/web_secret`，只有本人可读，Agent 的沙箱命令读不到。cookie 管 30 天，过半时换新的。没有单独的“退出所有浏览器”：删掉密钥文件再重启即可。密钥写不了时用临时密钥，只是重启后要重新登录。
- `wright open [端口]` 用同一把密钥签一个 5 分钟的登录凭据，打开正在运行的控制台。没登录的页面显示这条命令，并每 2 秒看一次是否已登录，登录后自己重新加载（`StartFailed.tsx`）。
- 浏览器会把 cookie 发给本机所有端口上的网页服务。内置网页预览的代理会去掉它，用户自己在浏览器里打开的本机网页不会。
- `wright "任务"`、`-c` 和 `--resume ID` 在输出网址前就打开会话并提交任务，会话编号放在同一个 fragment 的 `session` 里。页面显示那个会话后才移除它，中间即使整页刷新也不会丢。

- cookie 名带密钥的指纹，不带端口：同一个 `~/.wright` 的控制台共用一次登录，换端口也有效；密钥不同的（例如经 SSH 打开的服务器）名字不同，不会互相挤掉登录。
- 先监听端口，再输出和打开网址，服务完全启动前打开页面也不会被拒绝连接。
- 退出时所有会话同时开始关闭，合计最多等 5 秒，不按会话数累加。

## 新会话从哪里开始

页面中间是输入框，下面是工作的文件夹，默认是上次用的那个，换文件夹时打好的字跟着走（`useFolders.ts`、`FolderChoice.tsx`）。文件夹由用户定，模型不猜。

“不选文件夹”用 `~/.wright/chat` 这个空目录，它是一个普通项目，只是 `GET /workspaces` 里带 `chat: true`，由 `POST /workspaces/chat` 登记。所以会话、权限和沙箱都没有特例。选过一次才会出现在项目列表里，不能从列表移除。

## 这次带了什么

点输入框旁的圆环（`ContextRing.tsx`），开关右侧的“上下文”（`ContextPanel.tsx`）：带了哪几样、各占多少，悬停时说为什么带（`web.context_why.*`），自动想起的记忆写出是哪几条，点开看原文。以前中间还有一张卡片，和这里说的是同一件事，去掉了。

- 第一行是会话的预设，按钮和积木台与标题旁的是同一套（`SessionWork.tsx`）。标题旁的浮在会话上，用来快速换；这里的就地展开，不挡住下面的数字，边开关边看。改完由 `useSessionActions.ts` 重新取一次用量，没有事件会带来它。中途拆积木时有的模型开头不变（见 [工具中途增减](native-tool-calling.md#工具中途增减)），数字照实显示，所以可能降得很少。会话有自己的积木时（摘要里的 `blocks`）写“改过积木”；不写改了几处，因为没打开的会话不知道默认预设当时有哪些。
- 这里不开关单个 Skill 和 MCP 服务器，在“工具”页做：Skill 的开关存进项目设置，放在一个会话里会让人以为只管这个会话。只有连不上或要登录的 MCP 服务器才在这里出现（`McpTrouble.tsx`）。
- 各部分是本地估算，总数用服务商上次报的数，所以各行加起来和总数略有出入。
- 会话空闲时，估算的是下一次请求，还不知道会想起什么，所以另带上一次请求想起来的（`recalled`）。
- 记忆的名字由 `context_usage.py` 从请求原文里认出来。改记忆写进请求的格式时要同步改 `_MEMORY_NAME`，有测试。

## 刷新与重连

页面先取快照，再从快照的 `last_seq` 接事件流。断线后重取快照再连；连接稳定过一段时间后，下次重试重新从短间隔开始。

- 运行中的回合由两处折叠同一批事件：页面里的 `web/src/reducer.ts` 和服务端的 `DisplayFold`（供快照使用）。
  改一处的显示内容就要改另一处，否则刷新后的画面会和没刷新的不同。
  两边共用用例 `web/src/live-fold-contract.json`，由 `tests/test_web_stream_recovery.py` 和 `live-fold-contract.test.ts` 检查。
- 已取出队列、但还在等执行目录的消息，仍列在快照的 `queued_commands` 里，直到它的回合开始。
- 会话可以由另一个 Wright 进程拥有。页面仍连到本控制台，由它转接；拥有者退出后控制台接手，页面不用重新加载。
- 没有进程在执行、却仍记为运行中的回合，显示为“被中断”，不显示为完成。
- 服务端重启后旧登录失效，页面会提示去打开新网址，在原来的标签页里打开也行：只有 fragment 变化时浏览器不会重新加载，页面自己换取登录。同一浏览器重新登录后，原来的页面自动恢复，没发出的草稿还在。

## 只看不启动

查看已保存的会话不启动运行时，也不改存档；只有发消息或真正改动时才启动。

- 只读接口（上下文详情和请求、请求记录、变更、审阅、授权列表、分支、PR、技能列表）用 `RuntimeManager.reader()`：会话开着就读它，没开就返回 `SavedHandle`（`interfaces/saved_handle.py`），里面没有任何会改动东西的操作。写接口一律用 `RuntimeManager.get()`，会话没开时返回 404。新增只读接口时照此选择。
- 需要执行目录的读取先核对目录，规则和恢复会话时相同；目录没了就拒绝，不改读当前目录。
- 已保存会话的上下文由 `application/agent/kept_requests.py` 拼成：系统提示、工具和提醒来自请求记录里最后一次请求，对话来自存档。那次请求已清理时只有对话，返回里的 `saved` 说明是哪一种。
- 页面上，改动前先调用 `useWake()`（`components/inspector/wake.ts`）；旁问在提问、换模型或改写消息时才打开。
- 会话的 `talked_at` 是最后一次对话的时间，列表排序和 `--continue` 都用它。存档内容没变就不重写文件。

## 未提交的文件数

页头分支旁的数字、右侧面板“变更”标签的计数和概览“变更”卡片上的数字是同一个数：当前会话执行目录里 Git 还没提交的文件，
不区分是谁改的。会话自己改过的文件只在“变更”面板的“本次会话”视图里计数，不进标签。

- 数字来自 `GET /api/v1/sessions/<session>/git`（不恢复会话，已保存的会话读原来的目录）；没有打开会话时用
  `GET /api/v1/workspaces/<project>/git`。页面里由 `web/src/app/useGitStatus.ts` 统一读取，其他地方不要另外计数。
- 可能改了文件的工具调用、回合结束、后台命令、控制台终端里的命令结束、面板里的提交和撤销、重新连上、窗口回到前台时会重读。
  短时间内的多次请求合并成一次，同一页面同时最多一次；仓库越慢，间隔越长。页面在后台时不读。
- `git status` 用 `GIT_OPTIONAL_LOCKS=0`，不和 Agent 的 Git 命令抢 index 锁，10 秒没有结果就放弃。
  读不到时 `uncommitted_count` 是 `null`：页面先保留上一个数字并重试一次，再失败就不显示数字，不显示 0。

## 旁问

旁问是主会话的子会话：自己的消息、模型和回合，和主会话共用目录、权限和变更记录。一个会话可以有多个旁问，它们互相看不到。

- 接口都在 `/sessions/{id}/sides` 下：`GET` 列出问过话的旁问；`POST .../{旁问 ID}` 打开（没有就用这个 ID 新建）；`POST .../{旁问 ID}/leave` 在关掉标签时调用；`DELETE .../{旁问 ID}` 删掉。其余操作走普通会话的接口。
- 关掉标签不会删掉旁问：还在回答的继续回答，空闲的结束运行、留下记录，什么都没问过的直接删掉。概览的“旁问”卡片列出全部，可以重新打开或删除。
- ID 是 `<主会话 ID>-side-<8 位十六进制>`，由网页生成，`domain/model/session/side.py` 判断；早先每个会话只有一个，ID 是 `<主会话 ID>-side`，仍然认得。旁问不出现在会话列表里，不占运行名额，随主会话关闭、归档和删除，不能再开旁问，也不能用子 Agent。
- 第一个回合前，`application/session/side.py` 把主会话上次压缩之后的消息原样抄过来，再加一条说明边界的消息；前缀和 `cache_key` 与主会话一致，能用上厂商的缓存。以后每个回合前只补一段“主会话这期间发生了什么”。这些消息的来源是 `main_conversation`，不在界面上显示。
- 主任务运行时它不排队（不取执行目录的租约）。读文件和编辑照常，主任务改过的文件要重新读才能编辑；可能改动文件的命令先询问，见 [权限](permissions.md)。
- 权限模式、规则和“本次会话内允许”直接取自主会话，两边改动互相可见。它改的文件记在主会话的变更里。
- 前端：`useSideChats` 管列表、引用和删除，由 `SideChatScope` 提供给面板；每个标签自己用 `useSideChat` 连一个旁问，流式输出只重绘那个标签。面板复用主对话的 `Timeline`、`Composer` 和 `InteractionDock`。

两边互相引用：选中文字后出现按钮（`QuotePopover`），引用存在草稿里，和图片一样随消息单独发送、单独保存（消息的 `quotes` 字段，由 `domain/model/session/quotes.py` 检查），不写进用户的文字。每条记录来自哪边（`from`）、原文（`text`）和出处：`at` 是哪条消息、思考或工具调用，`nth` 是文字在其中第几次出现；来自旁问时，`side` 是哪一个旁问。组装模型请求时，`for_model` 才把它转成“The user quotes this from the main conversation:”加引用行，模型看不到出处；新增把消息交给模型的代码时也要经过它。引用不算用户自己说的话：记忆和权限规则只看用户打的字，自动审批另列为 `quoted_by_user`。终端和导出把引用显示在文字上方。

点击引用（发出前后都行）走和“跳到某次工具调用”同一套 `RevealCall`：先展开收起的内容，再滚过去标出那几个字；浏览器不支持标文字时框住所在段落。没有出处或出处已不在页面上时按文字查找，优先找没收起的；都找不到就提示。

## 右侧面板的标签

概览不能关闭，在它那一组里总排第一；其余都是标签。标签分成一组或几组，左右、上下拆分，可以嵌套，和编辑器一样。状态是一个值：`{root, focus, recent}`，`root` 是拆分的树，`focus` 是最近用的那组，新打开的标签放在那里。规则写成纯函数：树在 `web/src/components/inspector/panelLayout.ts`，标签在 `panelTabs.ts`。

- 标签 ID：固定的几种用名字（`changes`、`files` 等，各一个），文件是 `file:<路径>`，终端是 `shell:<id>`，旁问是 `aside:<旁问 ID>`。加新的一类时，图标和名称写在 `usePanelTabItems.tsx`，内容写在 `Inspector.tsx`。
- 按会话存在浏览器的 `localStorage`，只留最近 30 个会话。终端标签以服务端实际还开着的 Shell 为准（`syncShells`）。
- 变更、文件、单个文件和终端打开过就一直挂着，切走再回来滚动位置和终端画面都在；其余的只在显示时挂载。标签栏和内容都按树算出的位置绝对定位，拆分和移动只改位置和大小，不重新挂载，所以终端和 `iframe` 不会重来。
- 拖动用 `@atlaskit/pragmatic-drag-and-drop`，落点和预览在 `PanelDocking.tsx`：标签栏上是插入的位置，离边不到四分之一是在那一边拆分，中间是并进那一组。左右并排时面板和看变更时一样占半个窗口。
- 没有用 Dockview：它自带标签的结构和样式，gzip 后约 110 KB，键盘停靠只在付费版里。
- 终端设在对话下方时，面板里没有终端标签，“终端”快捷键打开的是下方那块。

### 页面预览

标签 `page:<网址>` 用 `iframe` 显示本机的页面，换网址时标签 ID 跟着换（`replaceTab`）。

- 控制台的 CSP 用 `frame-src` 只放行 `localhost` 和 `127.0.0.1`（任意端口）。外部网站不放行：多数网站本来就禁止嵌入。
- `iframe` 带 `sandbox`，不给 `allow-top-navigation`，里面的页面不能把控制台换掉。它和控制台不同源，读不到控制台的内容；写接口另有 `Origin` 检查，控制台自己也不允许被嵌入。
- 浏览器不告诉外层页面 `iframe` 为什么是空的，所以先问 `GET /api/v1/local-page?url=`（`interfaces/web/local_page.py`）：`unreachable` 时页面每 1.5 秒重问，服务启动后自动出现；`refused` 是跳转到了外部网站。这个接口只连本机，最多跟随 5 次跳转。`ok` 时的 `frame` 是 `iframe` 实际打开的地址。

#### 页面代理

控制台读不到不同源的页面，要在页面上点选，只能往页面里加脚本。所以每个本机服务器有一个转发它的小服务器（`interfaces/web/page_proxy.py`，只监听 `127.0.0.1`，端口由原地址算出，每次相同，页面存在浏览器里的数据不会丢），给每个 HTML 文档在最前面加一段 `picker.js`。

- 主机名和控制台相同，所以页面里靠 `SameSite` Cookie 的登录有效。转发时去掉控制台自己的登录 Cookie，`Origin` 和 `Referer` 换成页面原来的地址；`Host` 不是本机名字的请求不答。
- 页面自己的 CSP 保留，只放行这段脚本。`X-Frame-Options` 和 `frame-ancestors` 换成“只有控制台和页面自己可以嵌入”。
- 页面请求本机的另一个服务（例如开发服务器加单独的 API）时，来源地址变了，对方会拒绝。脚本把 `fetch`、`XMLHttpRequest`、`WebSocket` 和 `EventSource` 的这类请求改发到 `/__wright/with|without/<协议>/<主机:端口>/…`（带或不带 Cookie），代理按浏览器的 CORS 规则（`cross_origin.py`）先问对方是否允许页面**原来的**来源，允许才给结果。这个入口只接受页面自己发出的请求。
- 连着的服务器没有端口可用时，直接打开原地址，只是不能点选。

#### 在页面上点选

- 页面里的脚本在 `web/src/picker/`，单独构建成 `static/page/picker.js`（`vite.picker.config.ts`）。它画高亮和编号，收集元素信息，把页面画成 SVG；说明框、生成图片和发送都在控制台（`components/inspector/page/`）。两边用 `postMessage` 通信，格式在 `picker/protocol.ts`。
- 页面不可信：控制台只听这个 `iframe` 的消息，逐项检查格式和长度，页面的消息不能触发发送。SVG 只当图片画，不会运行脚本，也不会联网。
- 选中的内容作为 `from: "page"` 的引用和消息放在一起（`domain/model/session/quotes.py`）：`text` 是页面给的描述，`note` 是用户的话，`image` 指向消息里的截图。自动审查和“用户给出的链接”只认 `note` 和页面地址，描述算作引用的内容。
- 截图是用页面元素重画的，不是屏幕截图：跨域图片、视频、`canvas` 里受保护的内容和页面里的 `iframe` 可能是空白。页面策略禁止内联样式时不带网页字体。画不出来就只发文字。
- 组件名和文件来自框架的开发版信息（React 的 fiber、Vue 的 `__file`、Svelte 的 `__svelte_meta`），正式构建里没有。

## 加锁顺序

`SessionService` 的会话锁总在 `EventPublisher` 的锁之前获取：会话命令会在持有会话锁时发布事件。
需要在事件锁内读取会话状态的代码（如快照）走 `SessionService.capture`，不要直接调用 `EventPublisher.capture`，否则两个请求会互相等待。

## 输入框

- 输入框（`composer/MessageBox.tsx`）用 CodeMirror 6，改写已发出的消息也用它。里面存的始终是纯文字，`@[名字]` 只是显示成标签，所以草稿、发送和服务端都不用知道标签的存在。
- 中文输入法、撤销、粘贴、光标跳过标签由 CodeMirror 处理，不自己写 `contenteditable`。
- 每次内容变化都立刻写进草稿（`flushSync`），打完字马上按回车也不会漏掉最后一个字。
- CSP 不允许 `<style>`，而 CodeMirror 默认会往页面里插一个。构建时（`vite.config.ts` 的 `allowedStyles`）改为用 `adoptedStyleSheets`，不放宽 CSP。它的写法变了，构建会直接报错。

## 前端构建

源码在 `web/`（React + TypeScript）。改完后在 `web/` 下运行 `npm ci` 和 `npm run build`，
Vite 会把产物写进 `src/wright/interfaces/web/static`，也就是 `wright` 实际提供的目录。
构建产物随 Python 包一起发布。

## 执行目录：worktree 与当前检出

- Git 项目里，新建的 Web 会话默认使用独立 worktree：
  `~/.wright/worktrees/<project-id>/<session-id>`，分支名 `wright/<session-id>`。
- worktree 从创建时选的分支开始（`branch`，本地或远程跟踪分支），没选就用当前检出的 `HEAD`。来源分支记在会话的
  `base_branch` 里。`GET …/settings/worktrees` 列出可选的分支和下面的准备步骤。
- 创建后先复制 `.worktreeinclude` 点名、且确实被 Git 忽略的文件（`infrastructure/workspace/worktree_files.py`）。匹配交给
  Git 自己做；符号链接不复制，已有的文件不覆盖，复制失败只记日志。
- 然后运行准备命令（`application/composition/worktree_setup.py`）。来自仓库的命令按内容指纹批准一次，与项目钩子同一套答复。
  命令作为会话的第一条 `!命令` 执行，所以占用执行目录、输出、停止和留在历史里都沿用原有做法，用户的第一条消息排在它后面。
  没批准就不运行。
- 不带上未提交的改动。要使用这些改动，显式选择 **Current checkout**。
  使用当前检出的会话可以同时打开，回合排队执行，见 [multi-process-sessions.md](multi-process-sessions.md#执行目录的回合排队)。
- 非 Git 项目自动使用当前目录。
- 关闭会话会保存 checkpoint、停止它的运行时，但保留执行目录。
- 历史预览中的文件引用、目录浏览、文件搜索和读取使用原会话执行目录，不启动 Agent，也不占用活跃会话名额。
  展示的是该目录下文件的当前内容，不是消息生成时的快照。原 worktree 已删除或无法验证时，不回退到项目当前检出。
- 顶部的分支菜单可以切换或新建项目目录的分支（`POST …/workspaces/{id}/branch`，`SessionDirectory.switch_branch`）。
  切换时占用该目录，有回合在里面运行就拒绝。未提交的改动交给 `git switch` 带走，会被覆盖时 Git 拒绝，什么都不变；从不使用 `--force` 或 `--merge`。
  worktree 里的会话不能切换，因为它的目录和 `wright/<session>` 分支是一对。
- 会话可以在当前检出和 worktree 之间移动（`POST …/sessions/{id}/move`，`SessionDirectory.move`）。分支跟着会话走，两边不能同时检出它：
  - 移动时同时持有两个目录的执行权，拿不到就拒绝，不排队。会话先关闭，换目录后重新打开；旧的事件流断开，页面重连到新的。
  - 未提交的改动先存成快照提交，保留在 `refs/wright/moved/<session>`，然后才动文件（`infrastructure/workspace/handoff.py`）。中途失败会逐步撤销。
  - 目标检出有未提交的已跟踪改动时拒绝。原有的未跟踪文件记下来，移走时不带。`.worktreeinclude` 和 `.wright/worktrees.json` 属于项目，也不带。
  - 对话里加一条 `session_moved` 消息，告诉模型旧路径已经失效。
- 分支的去向在“变更”面板顶部（`web/src/components/inspector/branch/`，`application/workspace/branch.py`，路由在 `branch_routes.py`）：
  - 用户点按钮就是批准，不再走权限审批。Agent 自己推送仍走 `git_push` 和 `create_pull_request`。两边共用 `GitPublisher`：不执行仓库里的配置和钩子，不强制推送。
  - `GET …/branch` 只读本机，不联网。`GET …/pull-request` 通过 `gh api` 读一次 GraphQL；面板打开且页面可见时才定时刷新，检查进行中每 20 秒，否则每 2 分钟。
  - 失败日志和评论来自外部，作为附件放进输入框，由用户发送。
  - 本地合并先用 `git merge-tree` 判断冲突，有冲突就什么都不改。目标分支没被检出时，只更新引用，不碰文件。
  - 清理（`…/branch/finish`）要求分支的提交已在目标分支里，或对应的 PR 已合并且最后一次提交就是当前提交。工作树不干净时仍然保留。
- 归档时，只有 worktree 干净且在记录的基点之后没有新提交，才会删除它；否则保留分支和路径，留给人工检查。
  仍有其他打开的会话在用这个 worktree 时，归档和删除都会被拒绝。
  当前检出从不删除，所以使用当前检出的会话（包括分叉出来的会话）可以随时归档或删除，不受其他打开会话影响。
- 审查结果（`web/src/components/review/`）：`/review` 技能用 `report_findings` 工具交出路径、行号、严重程度、标题和说明，工具把那一行当时的文字一起放进 `display`。
  - 面板按这段文字在 diff 里找最近的一行，所以代码移动后仍能对上；找不到的显示在文件顶部，并说明代码已经改过。
  - 文件不在当前列表时依次找“未提交”和“整个分支”，都没有就显示在文件列表上方。
  - 只有最近一次审查进面板。“已交给 Agent”和“已忽略”只存在浏览器的 `localStorage` 里，不进会话记录。
- Changes 面板区分 Git 变更和会话写入，详见[变更审阅契约](changes-contract.md)。
- 共用同一执行目录的会话复用同一个 `ApplicationHost`，job 定义仍各自独立。

## MCP 服务器状态

- 服务器状态变化时发布 `session.mcp_updated`，每行带 `status`、`error`、`reason`（短代码，界面据此给出
  处理建议）和 `notes`（被略过的工具）。Context 面板据此更新，不轮询。
- `POST /api/v1/sessions/<session>/mcp/<name>/trust`（`{"approved": true}`）答复仓库自带的服务器，批准后当场连接。
- `POST /api/v1/sessions/<session>/mcp/<name>/reconnect` 立即返回，结果随后由同一事件送达。
  正在执行回合时只能重连没连上的服务器。
- 项目 `.wright/mcp.json` 的本地服务器以项目根目录为工作目录（worktree 会话是 worktree 的根目录），用户条目沿用 Wright
  的启动目录。目录在读配置时由 `core/paths.py` 的 `mcp_config_project` 定下，会话、定时任务、重连、“检查连接”和
  `--doctor` 都用它。
- 设置页的“检查连接”用单独的连接；检查通过后，如果当前会话里这个服务器没连上，页面再让会话重连。
- 设置页读到的 `args` 和 `url` 里，凭据显示为 `[redacted]`。保存时原样送回的遮罩换回文件里的值；
  对不上时要求重新输入，不会把遮罩写进文件。

## MCP 图片产物

MCP 工具返回的图片会复制到项目的托管产物里，历史和 checkpoint 只保存引用，不保存 base64。

- 认证后的访问入口是 `/api/v1/sessions/<session>/artifacts/<artifact>`，只提供该会话工具历史里记录过的引用。
- PNG/JPEG/WebP 会解码，并按声明的 MIME 类型校验，限制与上传附件相同。无效图片会明确报告，不会登记。
- 发给模型时，图片引用在厂商接口边界、对应批次的工具结果之后才解析。产物缺失或损坏时，给模型一条明确的"图片不可用"说明。
- 上下文估算会为这些引用预留图片预算。

## 界面语言

界面语言是应用级偏好，不属于项目或会话。它覆盖 Web、TUI 和 CLI 里的按钮、菜单、设置、
帮助、状态和权限提示，但不控制助手回复的语言：回复跟随用户的语言，发给模型的内部指令保持英文。

偏好保存在 `~/.wright/preferences.json` 的 `interface_language`。支持 `en` 和
`zh-CN`，无效值回退到英文。还没有保存时跟随系统：终端看 `LC_ALL`、`LC_MESSAGES`、`LANG`，
Web 看浏览器语言，都不是中文就用英文。

- CLI：`wright --interface-language zh-CN` 保存偏好并在本进程生效；`--help` 也使用已保存的语言。运行中的 CLI 不会切换。
- TUI：`/language` 查看当前语言，`/language en` 或 `/language zh-CN` 立即更新界面并保存，不重建 Agent、不清空会话、不中断任务。
- Web：顶栏的 Interface language 立即生效并保存同一个偏好，当前会话和运行中的任务不受影响。

### 常见错误的代码

常见错误带一个稳定的代码（`error.*`）和参数，界面按代码显示原因和下一步；没有代码的错误显示原文。

- 产生错误的地方用 `common/errors.py` 的 `coded()` 标上代码，`error_display()` 沿 `raise ... from` 链读取，中间层不用转抄。模型请求的失败由 `domain/model/llm/model_errors.py` 归类，只在能确定原因时给代码；原文先去掉 Key 和请求头。
- 回合失败时，代码随 `RunRecord` 保存，并写进 `turn.failed` 的 `code` 和 `params`，与其他通知相同，由 `web/src/notice-contract.json` 约束。HTTP 错误的 `detail` 是 `{message, code, params}`。
- 子 Agent 失败时，代码随 `AgentTaskRecord` 的 `error_code`、`error_params` 保存，供卡片和终端显示；工具卡片从 `ToolResult.display` 读取，这个字段不发给模型。主 Agent 读到的仍是 `error` 的英文原文，不含代码。
- ACP 编辑器只收到一段文字，`interfaces/acp` 在发送前按代码换成界面语言的说明。
- 终端和 Web 的下一步不同（`.env` 和命令行，或“设置 > 模型”），所以 `i18n/catalog.py` 和 `web/src/i18n.ts` 各写一份。新增代码时两边都要加，`tests/test_error_codes.py` 会检查。
