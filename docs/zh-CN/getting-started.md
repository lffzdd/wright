# 快速开始

[用户指南](README.md) · [English](../getting-started.md)

先安装 Git 和 [uv](https://docs.astral.sh/uv/)。Wright 需要 Python 3.10 或更高版本。执行一次以下命令即可安装 `wright`。

```bash
uv tool install git+https://github.com/lffzdd/wright
```

## 完成第一个任务

1. 在你要处理的项目目录打开终端，运行 `wright --interface-language zh-CN`。使用本地 Web 控制台期间保持终端运行。语言偏好会保存，以后直接运行 `wright` 即可。
2. 点击 **连接模型**，或进入 **设置 → 模型**，填写厂商的 API Key。连接第一家厂商时会自动设好主模型，可以在 **模型分配** 里更换。使用 ChatGPT 或自定义服务时，参阅[模型配置](models.md)。

   ![在设置的模型页展开 DeepSeek，输入 API Key 后选择保存并验证](../assets/guides/getting-started.zh.png)

3. 新建会话。如果希望 Wright 读到 Git 仓库里未提交的改动，选择 **当前检出**。也可以试试[隔离工作树](worktrees.md)。
4. 发送「请读 README，告诉我怎么运行测试，注明文件出处，不要修改文件」。对照文件检查回答，再点击回复下方的 **查看模型请求**，检查模型收到的内容。

想一打开就开始干活，把任务写在命令行里：`wright "登录测试为什么失败？"`。`--ui tui` 和 `--ui cli` 同样支持。用 `--attach 文件` 附上文件。

接下来如果要运行测试，批准前核对命令和目录。Windows 11 用户请先[初始化沙箱](permissions.md)。

## 只用终端

1. 连接厂商。把 Key 写入 `~/.wright/.env`，例如 `DEEPSEEK_API_KEY=...`；使用 [ChatGPT 套餐](models.md)则运行 `wright --chatgpt-login`。
2. 在项目目录运行 `wright --ui tui`。还没有默认模型时，它会列出现在能用的模型。选一个启动，例如 `wright --ui tui --model deepseek/deepseek-v4-pro`。
3. 输入 `/settings set llm.model 厂商/模型`，把它设为默认。以后直接运行 `wright --ui tui` 即可。

输入 `/` 查看命令，输入 `@` 引用文件，用 `/help` 查看按键。`Esc` 或 `Ctrl+X` 停止当前回合。`Ctrl+C` 清空输入或停止回合，连按两次退出。回合进行中发送的消息会排队，`/cancel` 列出它们和编号，`/cancel 2` 移除 2 号。`/tasks` 列出在后台运行的命令和子 Agent，`/tasks stop 1` 停止 1 号。

要给 Wright 看截图，复制后按 `Ctrl+V`（Windows 上用 `Alt+V`），或者把图片文件拖进终端。消息里会出现 `[Image #1]`，删掉它就不发送这张图。通过 SSH 使用时读不到你的剪贴板，请把图片存到那台电脑上，再用 `/attach 路径`。

要写长消息时，按 `Ctrl+G` 用你自己的编辑器写（`$VISUAL` 或 `$EDITOR`），保存并关闭后，文字会回到输入框。`↑` 逐条翻看之前发过的消息，`Ctrl+R` 搜索它们，两者也包括你在这个项目其他终端会话里输入过的内容。这些按键在 `--ui tui` 和 `--ui cli` 里都能用。

粘贴的长文本在输入框里显示为 `[Pasted text #1 +45 lines]`，Wright 收到的是全文。按一次退格就能整段删掉，按 `Ctrl+G` 可以看到全文。

`Shift+Tab` 依次切换模式：改动前先问、自动编辑、只做计划。前两种在 Wright 工作时也能切换；其他权限模式用 `/permission` 切换，除了计划模式都不用等它完成。`--ui cli` 里停止回合用 `Ctrl+C`，不用 `Esc`。

`/rename 名称` 给会话改名，方便以后在 `/resume` 和 Web 控制台里找到它。`/clear` 新开一个会话，当前会话仍会保存。

`/rewind` 回到之前某条消息之前。这条消息及之后的内容会从对话中移除，原文放回输入框供你修改。在 `--ui tui` 里，输入框为空时连按两次 `Esc` 也会打开这个列表。如果这些回合改过文件，Wright 会列出来，问你要不要一起恢复。在对话以外也改过、或者已经提交的文件会保持现状。

以 `!` 开头可以自己运行一条 Shell 命令，例如 `!git status`。它在你自己的 Shell 里运行，不需要审批，也不进沙箱，不会启动 Agent。命令和输出会留在对话里，下一条消息可以直接提到它们。回合进行中它会排队，`Ctrl+X` 可以停止它。`vim` 这类需要键盘操作的程序请在终端里运行。Web 控制台里也可以这样用 `!`。

`/diff` 列出这个会话改过的文件，`/diff 2` 查看 2 号文件的改动，`/diff all` 查看全部。`/copy` 复制最后一条回答，`/copy 2` 复制倒数第二条，`/copy all` 复制整个对话。`/export` 把对话保存为项目里的 Markdown 文件，也可以在后面写上文件名。`/context` 查看上下文被什么占用，以及到目前为止的 token 和费用。

终端在后台时，回合结束或需要你答复会发通知：iTerm2、Ghostty、kitty、WezTerm 和 Warp 弹桌面通知，其他终端和 tmux 里响铃。用 `/settings set ui.terminal_notifications off` 关闭，或设为 `bell` 只响铃，下次启动时生效。

退出时会打印继续这个会话的命令。

遇到问题先运行 `wright --doctor`。

## 换到终端继续

在同一项目中运行 `wright --ui tui --resume` 选择已保存的会话，或用 `wright --ui cli -c` 接着最近的存档继续。`wright -c` 和 `wright --resume 会话编号` 在 Web 控制台里打开。完整参数见 `wright --help`。

同一个会话可以在几个地方同时打开。如果它正在另一个 Wright 里运行（例如 Web 控制台或第二个终端），你会接到那个会话上：两边显示同样的对话，都能发消息、停止回合、切换模型和回答审批，先答的有效。关掉其中一处不影响其他地方。运行会话的那个 Wright 退出后，仍开着的一处会接着运行它。当时进行中的回合标为中断，不会自动重跑，发一条消息就能继续。

想换个方向试试又不改动原会话，在 `--resume` 或 `--continue` 后加 `--fork-session`，Wright 会把对话复制成一个新会话。

用 `--workspace DIR` 指定项目，用 `--model MODEL` 覆盖默认模型。接下来可以试试[在新会话中验证一条记忆](memory.md)。

## 笔记本、PDF 和图片

在任务里写上文件名就行，例如「在 `sales.ipynb` 里画出每月总额，并解释结果」。

- **项目以外的文件**：在网页控制台直接拖进输入框，在终端里用 `/doc 路径`。类型不限，每个最大 40 MB。Wright 用的是会话临时文件夹里的一份副本，不会改动你的原文件。
- **Jupyter 笔记本**：Wright 能看到每个单元格和它的输出，包括图表，也能单独修改、新增或删除某个单元格，文件的其余部分保持原样。替换代码单元格会清掉它的旧输出。想要新结果，就让 Wright 运行笔记本，这需要项目环境里装有 Jupyter。针对 `edit` 的权限规则对笔记本同样有效。
- **PDF**：Wright 按页读取文字。几乎没有文字的页面（例如扫描件）会同时以图片给模型看。图表或版式重要时，让 Wright 看页面本身就行。支持 100 MB 以内的文件，需要密码才能打开的除外。
- **图片**：模型能直接看到画面。支持 PNG、JPEG、WebP、GIF（取第一帧）、BMP、TIFF 和 AVIF。大截图和照片会缩小后再发送，避免被服务商拒绝。只支持文字的模型会收到“图片未显示”的说明，对话照常继续。

## 更新或卸载 Wright

运行 `uv tool upgrade wright` 升级到最新版本，运行 `uv tool uninstall wright` 卸载命令。会话、记忆和设置保存在 `~/.wright`，要一并清除就删掉这个目录。
