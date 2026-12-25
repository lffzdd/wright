# 在 GitHub Actions 中运行 Wright

[用户指南](README.md) · [English](../github-action.md)

这个 Action 在工作流里执行[一个任务](scripting.md)：审查拉取请求、回复评论，或做你描述的其他事。运行器需要是 Linux 或 macOS。

在仓库的 **Settings → Secrets and variables → Actions** 里添加模型厂商的 Key，再通过 `env` 传入，变量名用 [Wright 的名称](models.md)，例如 `OPENAI_API_KEY` 或 `DEEPSEEK_API_KEY`。

## 审查拉取请求

```yaml
name: Review
on: pull_request
permissions:
  contents: read
  pull-requests: write
jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: lffzdd/wright@main
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
        with:
          prompt: 审查这个拉取请求的改动，只报告真正的 bug。
          comment: true
```

每个拉取请求只保留一条评论，之后每次推送都更新它。`fetch-depth: 0` 取回完整历史，Agent 才能看到改动。GitHub 不会把 secrets 交给来自 fork 的拉取请求，这类运行会失败。

## 回复评论

不写 `prompt` 时，触发工作流的评论或 issue 就是任务。Agent 还会读到标题、描述和最近 30 条评论。

```yaml
name: Wright
on:
  issue_comment:
    types: [created]
permissions:
  contents: read
  issues: write
  pull-requests: write
jobs:
  answer:
    if: contains(github.event.comment.body, '@wright')
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{ github.event.issue.pull_request && format('refs/pull/{0}/head', github.event.issue.number) || '' }}
          fetch-depth: 0
          persist-credentials: false
      - uses: lffzdd/wright@main
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
        with:
          comment: true
```

只有对仓库有写权限的人能这样触发，其他人要写进 `allow-users`。评论触发时，GitHub 使用默认分支上的工作流文件，所以要先把它合并进默认分支。

## 允许修改文件

默认只读。放行任务需要的操作，再在后面的步骤里使用改好的文件。Action 本身不会提交。

```yaml
      - id: wright
        uses: lffzdd/wright@main
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
        with:
          prompt: 根据上个标签之后的提交更新 changelog。
          permission-mode: acceptEdits
          allow: |
            shell(npm test *)
      - run: git diff
```

## 输入

| 输入 | 含义 |
|---|---|
| `prompt` | 任务。不写时，评论或 issue 就是任务 |
| `model` | `厂商/模型`。不写时用默认模型 |
| `permission-mode` | `default`（只读）、`acceptEdits`、`auto` 或 `bypass`，见[权限](scripting.md#权限) |
| `allow`、`deny` | [规则](scripting.md#权限)，每行一条 |
| `max-steps` | Agent 最多执行多少步 |
| `json-schema` | [结果的结构](scripting.md#取得固定结构的数据)，直接写出或给出文件 |
| `working-directory` | 要处理的项目 |
| `comment` | 设为 `true` 时，把回答发到拉取请求或 issue |
| `allow-users` | 没有写权限但可以触发的用户，`*` 表示所有人 |
| `github-token` | 用来读取讨论和发表评论，默认是工作流自己的令牌 |

## 输出

`answer`、`status`（`completed`、`failed` 或 `cancelled`）、`structured-output`、`changed-files`（路径组成的 JSON 数组）和 `result-file`（完整结果的 JSON 文件）。回答也会写进任务摘要。没有完成的运行会让该步骤失败。

使用输出时，先放进 `env`，再在脚本里引用变量。直接把 `${{ steps.wright.outputs.answer }}` 写进 `run`，其中的文字可能会被当成命令执行。

## 注意事项

- GitHub 上的文字可能会误导 Agent。只给任务需要的权限，在它会读到陌生人内容时尤其如此。
- Agent 拿不到 `github-token`，沙箱里的命令也看不到你的 Key。`persist-credentials: false` 让检出的文件里也不留令牌。
- 已知的 Key 和令牌会从回答、摘要和评论里去掉。
- 在 GitHub 自己的 Linux 运行器上，Action 会安装 Bubblewrap，并允许非特权用户命名空间，沙箱需要它们。在自己的运行器上，请先装好 `bubblewrap` 和 `ripgrep`。
- `@main` 跟随 Wright 的最新版本。想固定版本，把 `main` 换成某个提交。
