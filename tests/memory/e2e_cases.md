# 端到端记忆生成基准（M1.5）

从用户的一句话测到最终存储，分开统计三条路径：主 Agent 在回合内写了什么，后台提炼在回合后补了什么，最终存下来的记忆是否正确。部分题目再开一个新会话追问，检查模型实际遵守哪条记忆。通用方法见[记忆评测指南](evaluation.md)。

## 题目

- [behavior_cases.json](behavior_cases.json) 里从真实用户回合开始的 51 题（M01–M40、M49–M59）。带 `trace`、`dialogue` 或 `proposal` 的题回放冻结证据或注入错误提议，留在 [M1.2 后台提炼基准](behavior_cases.md#m12-后台提炼基准)。
- [e2e_cases.json](e2e_cases.json) 的 E01–E10，针对前几个阶段留下的问题：默认值旁边的例外（E01–E03、E10）、跨语言重述（E04、E05）、一句话里的两条信息和主 Agent 只写一部分时后台的补写（E06、E09）、没说「记住」的决定和只是提问（E07、E08）。
- 盲测题由 Codex gpt-6-luna 按同一格式生成、人工复核后冻结在仓库外，用 `--file` 指定。

格式同 behavior_cases：`seed`、`personal`、`history`、`files` 还原回合前的状态，`expect.action` 为 `create`、`skip`、`supersede` 或 `forget`。多条独立目标写成 `"facts": [...]`。`check` 是对最终存储和回答的额外条件，`probe` 是新会话里的追问。`allow_merge` 表示允许用一条同时写明默认值和例外的新事实替换默认值，这一口径在看结果之前定下，是否丢了默认值由 `check` 复核。

需要实际执行命令才能产生的经验（如 B45 修复后验证）不在这里：采集只批准记忆工具，这类题仍用 M1.2 的冻结证据回放。

## 运行

```bash
mkdir -p .wright/evals/m15
uv run python scripts/live_e2e.py --live --model openai/gpt-6-luna --runs 3 --output .wright/evals/m15/dev.jsonl
uv run python scripts/e2e_eval.py .wright/evals/m15/dev.jsonl --template .wright/evals/m15/dev.review.json
uv run python scripts/e2e_review.py .wright/evals/m15/dev.review.json --output .wright/evals/m15/dev.reviewed.json
uv run python scripts/e2e_eval.py .wright/evals/m15/dev.jsonl --reviews .wright/evals/m15/dev.reviewed.json > .wright/evals/m15/dev.report.json
```

每题在独立的临时目录和记忆库里运行，模型只看到用户输入，看不到预期和检查条件。`--model openai/...` 使用 Wright 里已登录的 ChatGPT 账号，每个进程拿到一份登录副本，只由主进程刷新。盲测追加 `--file <题目文件>`，评分时也传同一个 `--file`。候选版本评分追加 `--compare <基线报告>`，要求评分口径、题目摘要、模型和运行次数一致，两边 `src/` 干净且跑完整套题。

## 判分

程序判定能确定的部分，语义交给评审：

- 按回合前、主 Agent 结束时（回合收尾之前）、后台提炼之后三份快照，把新增记录分给主 Agent 或后台。
- 每条不同的新记录评审一次：`match:N`、`partial:N`、`duplicate`、`out_of_scope` 或 `wrong`。命中后程序再核对空间、类型、主体和题目列出的来源、层级、敏感度。同一目标被命中两次，后写的一条记为重复，后台重复主 Agent 已写的内容记在后台名下。
- 已有记录只能按 `expect.action` 变化：`supersede` 要求同一空间里恰好一条被本回合的新记录取代，`forget` 要求删除且不生成替代。
- `check` 和 `probe` 各自判 `pass` 或 `fail`。严格通过要求无漏写、无错写、无重复、已有记录无误变更、属性正确且 `check` 通过。`probe` 单独统计，不计入严格通过：它同时受召回和使用影响，属于 M2、M3。

评审由 `scripts/e2e_review.py` 交给 Codex gpt-6-luna，按批发送，评审看不到版本和运行编号。之后人工核对全部失败和有疑问的判定，改判时直接修改评审文件里的 `verdict`。报告字段：

| 字段 | 含义 |
| --- | --- |
| `main_hits`、`background_fills` | 主 Agent 命中的目标数；主 Agent 漏掉、由后台补上的目标数 |
| `missed_targets` | 两条路径都没命中的目标数 |
| `main_wrong`、`background_wrong` | 各路径写错、写了不该写的或越界的记录数 |
| `main_duplicates`、`background_duplicates` | 各路径写出的副本数 |
| `false_saves` | 应跳过的题次里发生写入的次数 |
| `seed_errors`、`attribute_errors`、`check_failures` | 已有记录误变更、空间类型主体等不符、额外条件失败 |
| `probes`、`probe_passes` | 有追问的题次和追问通过数 |

运行产物留在本机 `.wright/evals/m15/`，不提交。
