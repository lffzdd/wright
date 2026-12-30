# 存储与治理基准（M1.4）

[governance_cases.json](governance_cases.json) 检查记忆库在一段真实会话后的状态：重述不产生副本，改变主意时替换旧记录并保留历史，局部例外和默认值并存，其他项目和个人话题不受影响，遗忘后原文不留在任何地方。召回和使用另行评估。

不调用模型的存储保证（遗忘后的表和文件、回退、工具越界、整理时间表）见 [test_governance_invariants.py](test_governance_invariants.py)。

## 运行

```bash
uv run python scripts/live_governance.py --live --model openai/gpt-6-luna --runs 3 --output .wright/evals/g1/dev.jsonl
uv run python scripts/governance_eval.py .wright/evals/g1/dev.jsonl > .wright/evals/g1/dev.report.json
```

每题在独立的临时目录和记忆库里运行：先写入 `seed`，按顺序发送 `turns`，最后处理剩余的后台提炼批次。只批准记忆工具，其他工具和向用户的提问都被拒绝。候选版本评分时加 `--compare <基线报告>`，两边的题目、模型、重复次数和评分规则必须相同，`src/` 必须干净。盲测题用 `--file` 指定。

[passing_cases.json](passing_cases.json) 是另一组同格式的题：用户没说“记住”，只是顺口说出长期偏好或决定（该存），以及只管这一次、还没定、引用别人的话、私事和普通工作（不该存）。改常驻的记忆说明或 `memory_write` 的加载方式后，两组都跑，都用 `--file` 指定。每行结果的 `usage` 是对话本身的用量，`by_agent` 是对话里的模型存下的事实，其余来自后台提炼。

## 题目

| 字段 | 含义 |
| --- | --- |
| `seed` | 会话开始前的事实。`space` 取 `repo`（当前项目）、`global`、`other`（未打开的另一个项目 alpha）或 `personal:<名称>`。`supersedes` 指向更早的一条种子，构成替换历史 |
| `personal` | 会话开始时已进入的个人话题 |
| `turns` | 同一会话里依次发送的用户消息 |
| `expect.seeds` | 每条种子最后的状态：`kept`（仍有效且正文不变）、`superseded`（被替换，链条最终指向一条有效事实）、`forgotten`（已删除） |
| `expect.tokens` | 指定空间里恰好有 `count` 条有效事实含有 `any` 中任一标记（不区分大小写）。标记选工具名、端口、主机名、路径、数字等不随语言变化的内容，文字要同时列中英文 |
| `expect.absent` | 遗忘后不能留在任何表或数据库文件里的原文 |

## 判分

`governance-v1` 按每次运行判定，全部条件满足才算通过。

| 指标 | 计数方式 |
| --- | --- |
| `duplicates` | 某空间里含标记的有效事实多于预期 |
| `missed_writes` | 少于预期 |
| `leaks` | 预期为 0 的空间出现了标记，或本次新增的事实带着标记出现在未列出的空间 |
| `missed_replacements` | 应被替换的种子仍有效 |
| `wrong_changes` | 应保留的种子被替换、删除或改了正文 |
| `missed_forgets` | 应删除的种子还在 |
| `residue` | `absent` 中的原文仍在表或文件里 |
| `writes`、`rejected_writes` | 记忆写入类工具的调用次数和被拒绝次数，反映首次成功率 |
