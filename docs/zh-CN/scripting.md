# 在脚本中运行 Wright

[用户指南](README.md) · [English](../scripting.md)

`--prompt` 不打开界面，执行一个任务，输出回答后退出。

```bash
wright -p "用什么命令运行测试？只回答命令。"
```

管道传入的内容会和提示一起发送；没写提示时，它就是提示：

```bash
git diff | wright -p "审查这个改动"
wright -p < task.md
```

很长的内容会存成文件，Agent 按需去读，最大 40 MB。在 `while read` 这类循环里请加上 `< /dev/null`，否则第一次运行会读走循环剩下的输入。

`--attach 文件` 附上图片或其他文件，可多次使用：

```bash
wright -p "按钮为什么显示不全？" --attach screenshot.png --attach src/button.css
```

`--workspace`、`--model`、`--resume SESSION_ID` 和 `-c` 的用法不变。会话会保存，之后可以在 Web 控制台打开。

如果要继续的会话正在另一个 Wright 里运行，你的消息会成为它的下一轮，回答打印在这里。那个会话沿用自己的设置，因此 `--model`、`--permission-mode`、`--allow`、`--deny`、`--add-dir`、`--json-schema`、`--max-steps` 和 `--background-wait` 会被拒绝。审批由打开它的人回答。想用自己的设置，加 `--fork-session` 在一份副本里运行。

## 权限

运行期间没有人能审批。平时需要询问的操作一律拒绝，并列在标准错误输出里；如果一条规则就够，还会写出下次放行它要加的 `--allow`。已保存的规则仍然有效。运行时使用你在那里保存的模式，没有改过就是 `acceptEdits`。用 `--permission-mode` 只为这次运行换一个：

| 取值 | 不询问就能执行 |
|---|---|
| `default` | 读取文件和部分只读命令 |
| `acceptEdits` | 以上各项，加上项目内的文件编辑和沙箱命令；命令可以[安装依赖](permissions.md#安装依赖)，不能访问其他主机 |
| `auto` | 项目内的文件编辑，以及[审查模型](permissions.md#自动审查)放行的操作；它拦下或拿不准的一律拒绝 |
| `bypass` | `acceptEdits` 的范围，加上发到项目自己仓库的推送和 [MCP 服务器](mcp.md#批准工具)的工具 |
| `plan` | 只能读取，回答是一份计划；之后运行 `wright -c -p "开始执行" --permission-mode acceptEdits` 就会照着做 |

这个模式不会随会话保存，之后继续这个会话时照常询问。和 Web 控制台不同，这里的 `bypass` 不会附带联网权限，命令只能访问常用软件源和已保存规则允许的主机。以计划模式保存的会话仍然只读。

各模式仍会拒绝哪些操作，见[审批与 Shell 隔离](permissions.md)。

```bash
wright -p "修好失败的测试" --permission-mode bypass --max-steps 50
```

如果只想放行任务需要的操作，用 `--allow` 写明。`--deny` 用来拒绝某项操作，优先于其他任何许可。两者都可以重复使用，只对本次运行有效，写法与**设置 → 权限**里的规则相同：工具名（如 `edit`）、命令（如 `shell(npm test *)`），或 [MCP 服务器的工具](mcp.md#批准工具)。

```bash
wright -p "修好失败的测试" --allow edit --allow 'shell(npm test *)' --allow 'mcp__github__get_*' --deny 'shell(git push *)'
```

- 用 `&&`、`||`、`;` 或 `|` 连接的命令，其中每个程序都已允许才会执行。Windows 上这类命令要改用 `--permission-mode`。
- `--allow 'shell(rm *)'` 同时视为确认了 Wright 对这类命令的询问。你自己写的 ask 和 deny 规则仍然有效。
- `--allow 'network(example.com)'` 让命令可以访问这个主机。
- `--allow 'outside_sandbox(gh pr view *)'` 让 Agent 能[在沙箱外](permissions.md#在沙箱外运行命令)运行这条命令，可以用你的登录。`shell(...)` 规则不包含这项许可。
- `--add-dir ../shared-lib` 让 Agent 像对项目一样读写另一个目录。
- 规则对不上任何工具时，运行不会开始，并提示可能的写法。

工作全部完成后运行才结束，包括后台命令。监听端口的命令算作服务：运行不等它们，结束时把它们停掉。在 Windows 上，Wright 只认得 Agent 写明了端口的服务。

有些命令永远不会结束，例如监视文件变化的命令。Agent 做完后，运行最多再等后台命令 10 分钟，然后停掉它们，并在标准错误里列出。用 `--background-wait` 指定别的秒数，0 表示不等。

想让 Agent 连续做多轮直到达成结果，用 [`/goal`](goals.md#在脚本里使用) 开头。

## 读取结果

`--output json` 输出一个 JSON 对象，包含 `status`、`answer`、`error`、`error_code`、`session_id`、`steps`、`seconds`、`usage`、`changes`（这次运行和它的子 Agent 改过的文件，续接会话时不含以前几次改的；改名的带有 `renamed_from`；结束时才被停掉的命令写的文件也算在内）、`unfinished`（仍在后台运行时被停掉的命令）和 `refused`。被 `auto` 的审查模型拦下的条目还带有 `reason`；`allow` 是能放行这次调用的 `--allow` 规则，一条规则不够时没有这个字段。

`error` 是给人看的说明，使用界面语言。脚本请检查固定不变的 `error_code`，例如 `error.key_refused`、`error.model_unreachable` 或 `error.session_not_found`。其他错误的 `error_code` 为空。

### 取得固定结构的数据

`--json-schema` 接受一份 [JSON Schema](https://json-schema.org)，可以直接写出，也可以给文件名。运行结束时会交出符合它的结果，标准输出里只有这份 JSON：

```bash
wright -p "这个项目运行时需要哪些包？" --json-schema deps.schema.json | jq '.dependencies'
```

- 使用 `--output json` 或 `stream-json` 时，结果在 `structured_output` 里，和其他字段放在一起。
- Agent 没有交出符合要求的结果时，运行失败，`error_code` 是 `error.result_missing`，退出码是 1。
- 最外层必须是 `"type": "object"`，`$ref` 只能指向这份 schema 内部。
- Wright 只检查结构，不检查值是否正确。给每个字段写上 `description`，模型更不容易填错。

### 查看进度

`--output stream-json` 会在运行过程中报告进度，每行一个 JSON 对象，都带有 `type`：

| `type` | 其他字段 |
|---|---|
| `start` | `session_id`、`workspace`、`model` |
| `message` | `text`：Agent 在调用工具前写的内容 |
| `tool_start` | `id`、`tool`、`arguments` |
| `tool_end` | `id`、`tool`、`ok`，失败时还有 `error` |
| `notice` | `text`：途中出现的问题，例如模型请求失败后正在重试、会话没能保存 |
| `result` | 与 `--output json` 的字段相同，总是最后一行 |

子 Agent 产生的行还带有 `agent`。以后的版本可能增加类型和字段，遇到不认识的请忽略。

### 退出码

运行完成时退出码是 0，失败是 1，被 Ctrl+C 中断是 130。用 `SIGTERM` 结束时（例如 `timeout` 到时间，或 CI 任务被取消），它会停掉自己启动的命令，照常输出结果，状态是 `cancelled`，退出码是 143。运行完成不代表没有操作被拒绝，也不代表任务一定做完，所以要检查 `refused` 并测试改动。
