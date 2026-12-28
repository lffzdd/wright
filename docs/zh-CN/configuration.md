# 配置参考

[用户指南](README.md) · [English](../configuration.md)

## 选择配置范围

| 位置 | 用途 |
|---|---|
| `~/.wright/settings.json` | 新会话使用的个人默认值 |
| 项目下的 `.wright/settings.json` | 允许由项目指定的选项，例如文档检索路径 |
| `~/.wright/AGENTS.md` | 对所有项目生效的[个人说明](#写下长期有效的说明) |
| 系统钥匙串，或 `~/.wright/.env` | [厂商的 Key](models.md#key-存在哪里) |
| `~/.wright/providers.json` | [厂商地址](models.md)和模型 ID |
| `~/.wright/mcp.json` | [MCP 服务器](mcp.md) |
| `~/.wright/skills/` | 各项目共用的[技能](skills.md) |
| `~/.wright/agents/` | 各项目共用的[子 Agent](subagents.md) |
| `~/.wright/projects/<id>/` | 会话、追踪记录和定时任务 |
| `~/.wright/worktrees/<id>/<session>/` | [会话工作树](worktrees.md) |

普通设置的优先级从高到低依次为命令行参数、环境变量、允许生效的项目设置、用户设置和内置默认值。恢复会话时沿用会话中选定的模型，除非用 `--model` 指定。可以通过 `WRIGHT_HOME` 更改用户数据目录。

## 修改默认值

把需要的字段合并到用户设置文件。下例关闭自动标题，将模型请求保留三天，并开启项目文档检索。

```json
{
  "session": { "auto_title": false },
  "logging": { "request_days": 3 },
  "knowledge": { "enabled": true, "paths": ["docs", "README.md"] }
}
```

新建会话验证效果。将 `logging.request_days` 设为 `0` 可停止记录新请求。将 `memory.enabled` 设为 `false` 可关闭常规记忆召回和采集，仍可查看[已有记忆](memory.md)。

字段类型和环境变量见[技术配置表（英文）](../architecture/settings.md#keys)。

## 语言服务器：检查修改、查找符号

装有对应语言的语言服务器时，Wright 会用它检查每次修改。模型能看到这次修改引入的错误，包括它改过的其他文件里的，可以马上修复。原来就有的错误不会报告。这些错误也会显示在修改卡片上。

模型还能用 `code_lookup` 工具问它：函数定义在哪、谁在用、类型是什么。和搜索文字不同，它分得清同名的不同东西。项目用到的语言装有语言服务器时，新会话就有这个工具。

| 语言 | 语言服务器 |
|---|---|
| Python | `basedpyright` 或 `pyright` |
| TypeScript、JavaScript | `typescript` 7 或更新版本；更早的版本用 `typescript-language-server` |
| Go | `gopls` |
| Rust | `rust-analyzer` |
| C、C++ | `clangd`，并且有 `compile_commands.json` |

其他语言可以用[插件](plugins.md)添加。语言服务器可以装在项目里（`.venv` 或 `node_modules`），也可以装在 `PATH` 中的任何位置。`wright --doctor` 会列出找到的语言服务器。它在沙箱里运行，不能联网，也不能改动你的项目。Windows 上暂时不能用。把 `tools.check_edits` 设为 `false` 可以关闭检查；把 `code_lookup` 加进 `tools.disabled` 可以去掉这个工具。

## 写下长期有效的说明

把 Agent 应该始终知道的事写进 `AGENTS.md`：怎么跑测试、遵循什么风格、哪些内容不要动。Wright 在每个回合开始时读取这些文件，改动从你的下一条消息起生效。子 Agent 和定时任务也会收到。顺序从通用到具体：

1. `~/.wright/AGENTS.md`，对你的所有项目生效。
2. 项目里的 `AGENTS.md`。如果打开的是 Git 仓库里的某个目录，从它往上直到仓库顶层的 `AGENTS.md` 也算在内。
3. 同一目录下的 `AGENTS.local.md`，写只和你自己有关的内容。请把它加进 `.gitignore`。
4. 子目录里的 `AGENTS.md`。Agent 知道它们在哪里，改动对应目录的文件前会先读。

目录里没有 `AGENTS.md` 时，改读 `CLAUDE.md` 或 `.claude/CLAUDE.md`，所以为 Claude Code 配置过的项目可以直接使用。两者都有时，只看 `AGENTS.md`。`CLAUDE.local.md` 的作用和 `AGENTS.local.md` 相同。`.claude/rules/` 里的规则也会读取；文件开头用 `paths` 限定了范围的，Agent 在改动匹配的文件之前才读。

要引入另一个文件，在代码以外的任意位置写 `@` 加路径，例如 `见 @docs/style.md`，`@` 前面要有空格或位于行首。路径相对于当前这个说明文件，被引入的文件还可以再引入别的，最多四层。项目里的文件只能引入仓库以内的文件，`.env` 等存放凭据的文件一律不读。你的个人说明可以引入任何位置的文件，例如 `@~/notes/style.md`。HTML 注释不会发给模型，可以用来给其他人留言。

内容冲突时，以更具体的为准。每个文件最多读取 20,000 个字符，引入的文件和规则合计最多 40,000 个；超出时会告诉 Agent 缺了哪个文件，由它按需去读。Agent 不能修改你的个人说明，请自己编辑，或者从 Web 控制台设置里的文件列表打开。

## 启用钩子

[钩子示例](../../examples/lifecycle-hooks.example.json)演示如何在调用工具前或 Agent 停止时执行检查。脚本名是占位符，请换成自己审查过的脚本，去掉不用的条目。只用一次时，运行 `wright --hooks-config /absolute/path/to/hooks.json`；想每个会话都用，在 `~/.wright/settings.json` 里把 `hooks.config` 设为它的路径。`matcher` 里多个工具用 `|` 分开，例如 `edit|write`；`*` 代表任意文字。

Claude Code 格式的文件也能用，可以直接填 `~/.claude/settings.json`。这些钩子看到的仍是它们熟悉的工具名，如 `Bash`。Wright 没有的事件（如 `Notification`）会跳过。

### 仓库自带的钩子

仓库可以在 `.claude/settings.json`、`.claude/settings.local.json` 或 `.wright/hooks.json` 里自带钩子。你批准之前，它们不会运行。打开项目时 Wright 会列出这些命令，你对全部钩子回答一次：

- **网页控制台**：在输入框上方选**运行**或**不运行**。之后可以在设置页查看和更改。
- **终端界面**：输入 `/hooks` 查看，再输入 `/hooks trust` 或 `/hooks distrust`。当前会话立即生效。
- **会话之外，例如运行 `wright -p` 之前或在编辑器里使用时**：在项目目录里运行 `wright hooks` 查看，再运行 `wright hooks trust` 或 `wright hooks distrust`。

Wright 会为这个项目记住答案，Wright 为它建的 worktree 也适用；仓库改动钩子后会重新询问。在 CI 里可以设置 `WRIGHT_TRUST_PROJECT_HOOKS=1`（`hooks.trust_project`），不询问直接运行；只对你信任的仓库这样做。

钩子在本机的沙箱外执行，不单独触发工具审批，启用前务必核对命令。
