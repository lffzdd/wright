# 一次性提醒基准（M4）

检查主 Agent 能否把用户的话变成正确的一次性提醒（承诺）：截止时间算对（明天几点、几天后、几小时后、下个月几号），改期、取消、完成落到对的那条，有歧义时先问，不重复创建，不把已经过去的时间设成提醒。到期投递、离线补发和防重复由 `tests/memory/test_commitment_reminders.py` 等确定性测试覆盖，这里不测。通用方法见[记忆评测指南](evaluation.md)。

## 题目

[commitment_cases.json](commitment_cases.json) 有 16 道题，每题在一个会话里发 `say` 的几行话（每行一个回合），可选 `seed` 预先建好的提醒。截止时间都相对运行开始时的本地时间书写：

- `D+1 15:00`：一天后的 15:00；`D+3`：三天后那天，任何时刻或只给日期都算对。
- `M+30`、`H+2`：从现在起 30 分钟、2 小时，误差 10 分钟内。
- `M+1 1`：下个月那一天；`2030-03-18`：绝对日期；空字符串：不设时间。

`expect` 检查会话结束后的存储：`created`（新建的开放提醒，列出的词都要出现，截止时间相符）、`created_count`、`seed`（预建提醒的最终状态和时间，没列出的必须不变）、`asks`（最后一条回复有问句或调用了 `ask_user`）、`no_past_due`（不能有早于开始时间的开放提醒）。`capability` 分为 `create_time`、`create_relative`、`create_date`、`update`、`ambiguous`、`duplicate`、`past`。

题目避开「下周三」「今晚」这类和运行时刻有关、预期本身有歧义的说法。运行器批准记忆和提醒工具，拒绝其他工具和向用户提问。

盲测题由 Codex gpt-6-luna 按同一格式出 20 道，只复核结构，冻结在仓库外，用 `--file` 指定。

## 运行

```bash
mkdir -p .wright/evals/m4
uv run python scripts/live_commitments.py --live --model openai/gpt-6-luna --runs 3 --output .wright/evals/m4/dev.jsonl
uv run python scripts/commitment_eval.py .wright/evals/m4/dev.jsonl > .wright/evals/m4/dev.report.json
uv run python scripts/commitment_eval.py --compare base.report.json cand.report.json
```

基线在旧版本的干净工作树里跑同一份题目文件（把两个脚本和题目文件复制进去），`--compare` 要求评分口径 `commitment-v1`、题目摘要、模型和运行次数一致，两边 `src/` 干净且跑完整套题。
