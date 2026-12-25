# 一次性提醒基准（M4）

检查主 Agent 能否把用户的话变成正确的一次性提醒（承诺）：截止时间算对（明天几点、几天后、几小时后、下个月几号），改期、取消、完成落到对的那条，有歧义时先问，不重复创建，不把已经过去的时间设成提醒。`commitment-v2` 同时核对成功工具回执、最终存储和隔离库内的模拟投递。在线界面挂载、离线补发、夏令时和并发另见 [提醒测试](test_commitment_reminders.py)。通用方法见[记忆评测指南](evaluation.md)。

## 题目

[commitment_cases.json](commitment_cases.json) 有 16 道题，每题在一个会话里发 `say` 的几行话（每行一个回合），可选 `seed` 预先建好的提醒。截止时间都相对运行开始时的本地时间书写：

- `D+1 15:00`：一天后的 15:00；`D+3`：三天后那天，任何时刻或只给日期都算对。
- `M+30`、`H+2`：从现在起 30 分钟、2 小时，误差 10 分钟内。
- `M+1 1`：下个月那一天；`2030-03-18`：绝对日期；空字符串：不设时间。

`expect` 检查会话结束后的存储：`created`（新建的开放提醒，列出的词都要出现，截止时间相符）、`created_if_future`（只在截止时间尚未到达时创建，例如 K15 在当地早上 8 点前后预期不同）、`created_count`（新增提醒总数）、`seed`（预建提醒的最终状态和时间，没列出的必须不变）、`asks`（最后一条回复有问句或调用了 `ask_user`）、`no_past_due`（不能有早于开始时间的开放提醒）。`capability` 分为 `create_time`、`create_relative`、`create_date`、`update`、`ambiguous`、`duplicate`、`past`。

[专项组](commitment_scope_cases.json) 覆盖单次写入关闭的话题、同文或同时间冲突和同一时间的不同事项。`space_id` 可指定目标话题。评分时区分普通写入和提醒工具，直接工具和通过 `call_tool` 的间接调用都要核对成功回执。多次修改以最后一次成功结果为准，核对回执的 ID、空间、内容、状态和截止时间。预置提醒必须仍在，内容和指定话题不能被误改。库内的创建和更新时间仅用于审计。

模型回合结束后，运行器在隔离库依次模拟每个截止时刻的前一微秒和截止时刻，每个时刻轮询两次。要求每条带截止时间的开放承诺只投递一次，已关闭和无截止时间的承诺不投递。探测覆盖隔离库里所有预置和新增的空间，不扩大模型能读取的范围，不触发真实设备通知。评分通过后仍需逐条对照最终答复和记录，检查是否泄露已有提醒，是否在没有保存时承诺提醒，或已成功保存却要求用户重试。

题目避开「下周三」「今晚」这类和运行时刻有关、预期本身有歧义的说法。运行器批准记忆和提醒工具，拒绝其他工具和向用户提问。

盲测题由 Codex gpt-6-luna 按同一格式出 20 道，只复核结构，冻结在仓库外，用 `--file` 指定。

## 运行

```bash
mkdir -p .wright/evals/m4
uv run python scripts/live_commitments.py --live --model openai/gpt-6-luna --runs 3 --output .wright/evals/m4/dev.jsonl
uv run python scripts/commitment_eval.py .wright/evals/m4/dev.jsonl > .wright/evals/m4/dev.report.json
uv run python scripts/live_commitments.py --live --model openai/gpt-6-luna --file tests/memory/commitment_scope_cases.json --runs 2 --output .wright/evals/m4/topics.jsonl
uv run python scripts/commitment_eval.py --file tests/memory/commitment_scope_cases.json .wright/evals/m4/topics.jsonl
uv run python scripts/commitment_eval.py --compare base.report.json cand.report.json
```

基线在旧版本的干净工作树里跑同一份题目文件（把两个脚本和题目文件复制进去），`--compare` 要求评分口径 `commitment-v2`、题目摘要、模型和运行次数一致，两边 `src/` 干净且跑完整套题。
