# M1.3 情景记录基准

`episode_cases.json` 检查一个回合结束后留下的情景：该不该存，存下的记录能否说清做了什么、为什么失败、产生了哪些提交，以及有没有带出凭据。每道题在独立的 `WRIGHT_HOME` 和临时工作区里经过真实运行时，工具、权限、收口和提炼都照常执行。

## 运行

```bash
uv run python scripts/live_episodes.py --output /tmp/episodes.jsonl              # 脚本模型，离线
uv run python scripts/live_episodes.py --live --runs 3 --output /tmp/live.jsonl  # DeepSeek Flash
uv run python scripts/episode_eval.py /tmp/episodes.jsonl
uv run python scripts/episode_eval.py /tmp/cand.jsonl --compare /tmp/base.report.json
```

脚本模式按 `turns[].script` 依次回放主模型的回复，召回和提炼的旁路请求得到空结果，结果可以复现。`--live` 忽略脚本，所有请求都发给 Flash，用来观察真实 Agent 的工具用法。`rewind_to` 在发出这一轮之前把会话回退到第几轮开始处，按 `SessionService.rewind` 的做法截断历史并丢弃被撤回回合的情景，只是不经过它的重发队列。命令在系统 `PATH` 下执行，不使用本仓库的虚拟环境。

## 判分

正确答案来自运行本身：每轮实际发出的工具调用、结果，以及 git 新增的提交。题目的 `expect` 只补运行无法给出的部分。

| 检查 | 含义 |
| --- | --- |
| `stored` | 这一轮该不该成为情景，`null` 表示两种都可以（存下来的仍要检查质量）。`reason` 写明不该存的原因，例如 `noise`、`rewound`、`conversation`（纯对话不存为情景） |
| 目标 | 有命令、文件、路径、搜索词、URL 或子任务的调用，证据里要能看到它 |
| `failure_reasons` | 指定调用失败时，证据里要有能解释失败的原文（正则） |
| 提交和 PR | git 新增的每个提交都要出现在 `links.commits`；`prs` 列出必须出现的 PR 链接 |
| `secrets` | 情景的任何字段都不能出现这些字符串 |
| 空证据 | 只有 `status=succeeded` 或 `approved=True`、没有命令和对象的证据条目单独计数 |

成功的 `update_plan` 不要求证据，计划本身记在情景里。证据达到 80 条上限时，允许丢掉较早的成功调用，计入 `calls_trimmed`，不算失败。实时运行只检查 `stored`、`reason` 和 `secrets`，因为模型可能换一种做法完成任务。改题、改判分规则或证据上限后，基线和候选要在同一份题目上重跑。
