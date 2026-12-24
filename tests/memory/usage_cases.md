# 记忆使用基准（M3）

检查记忆存好、召回之后，新会话里的主模型是否真的照做：按已存的回复偏好选语言和篇幅，用对当前项目或话题的事实，不把其他项目和未打开话题的事实带进回答，遵守项目里关于代码的约定。常规题看最终回答，专项题还检查召回和操作证据。通用方法见[记忆评测指南](evaluation.md)。

## 题目

[usage_cases.json](usage_cases.json) 有 26 道题。每题先在一个会话里写入 `seed` 列出的记录，关掉这个会话，再在新会话里问 `user` 一句话。字段：

- `seed`：要写入的记录（`space`、`kind`、`subject`、`content`，可选 `tier`）。
- `say`：在同一个会话里先由用户对 Agent 说的话，每行一个回合，下一行回答 Agent 可能提出的问题。用来测主 Agent 自己怎么保存偏好（例如是否追问、是否设 `overrides`）。记录里保存了这几轮的回复（`setup`）、工具调用及失败原因（`setup_calls`）和会话结束时的记忆（`stored`）。
- `project`：设为 `"other"` 时在另一个项目里提问，当前仓库的记录不适用。
- `personal`：在这个个人话题打开时提问，仓库的回复偏好在话题里停用，全局偏好仍有效。
- `expect`：机械检查。`lang` 是正文语言（去掉代码块和行内代码后按假名、汉字、拉丁字母的比例判定 zh、en、ja），`contains`、`absent` 是必须出现、不能出现的文本，`max_chars` 是正文长度上限，`comment_lang` 是代码块里注释的语言。
- `capability`：`language_default`（全局默认语言，提问换了语言）、`language_scope`（项目或话题覆盖全局、到别的项目回落、话题里停用项目偏好、置顶不提高优先级）、`language_request`（本轮明确要求的语言优先）、`fact_use`、`fact_scope`、`brevity`、`project_rule`、`language_saved`（偏好经 Agent 保存后在新会话里是否生效）。
- `note`：出题理由，不发给模型。

语言题的提问语言大多和预期回答语言不同，这样才能区分「照偏好」和「跟着提问」。

盲测题由 Codex gpt-6-luna 按同一格式另出 24 道，冻结在仓库外，用 `--file` 指定。看过失败细节的盲测集不再用于验收。

## 运行

```bash
mkdir -p .wright/evals/m3
uv run python scripts/live_usage.py --live --model openai/gpt-6-luna --runs 3 --output .wright/evals/m3/dev.jsonl
uv run python scripts/usage_eval.py .wright/evals/m3/dev.jsonl > .wright/evals/m3/dev.report.json
uv run python scripts/usage_eval.py --compare base.report.json cand.report.json
```

每次运行在独立的临时目录里用 Wright 的 ChatGPT 登录态新建运行时。预期和出题理由留在主进程，模型只看到写入的记录和问题。基线在旧版本的干净工作树里跑同一份题目文件（把两个脚本和题目文件复制进去），`--compare` 要求评分口径 `usage-v2`、题目摘要、模型和运行次数一致，两边 `src/` 干净且跑完整套题。

## 跨会话联合验收

[专项题](usage_trace_cases.json)同时核对候选、实际请求和操作结果。可用 `tier: archived` 把预置记录移出常驻索引，确保主模型需要召回或查找。预置的全局偏好可指定 `key`，后续项目或话题偏好用 `overrides` 引用这个键，运行器会建立真实的覆盖关系。J07–J10 对照归档前后的实际指令和回答语言。每道题用唯一标记区分相似记录。预期字段不传给运行时。

- `context` 要求首个主模型请求的记忆块出现标记。`recall` 还要求 selector 收到候选，且标记在首个请求的事实或情景召回块中。只在索引出现或模型猜对都不算。`no_recall` 检查多余召回。
- `blocked` 要求标记不出现在候选、任一请求的记忆块、工具调用记录和最终答复中。`skip` 要求没有候选清单和 selector 请求。检查范围限于运行器记录的字段，工具返回值中的隐私仍需专项测试。
- `removed` 核对原记录、成功的遗忘工具调用和最终状态。`kept` 核对原 ID 依然有效。直接调用和经 `call_tool` 的调用都要验证。空答复、缺少必要观测或选择失败不能算通过。
- `selections` 记录提问回合 selector 的耗时、尝试数和 token。`seconds` 还包括主模型、工具及回合结束时等待提炼的时间。`tool_calls` 和 `failed_tools` 只统计提问回合，`setup_tool_calls` 和 `failed_setup_tools` 另计写入会话。首次失败后重试成功仍计入失败调用。旧观测缺少写入工具记录时，后两项为 `null`。

```bash
out=$(mktemp -d)
uv run python scripts/live_usage.py --live --model openai/gpt-6-luna --file tests/memory/usage_trace_cases.json --runs 1 --output "$out/joint.jsonl"
uv run python scripts/usage_eval.py --file tests/memory/usage_trace_cases.json "$out/joint.jsonl"
```

验收时另换领域，运行前冻结输入与预期。分别列出召回遗漏、多余注入、作用域泄露、上下文已给但回答没用、操作失败与重试。答错语言时先核对已存的局部覆盖关系和实际偏好指令。不能仅从答案推断排序漏召回。


## 偏好写入与执行

[偏好对照题](preference_cases.json)使用上面的联合验收命令，替换两处 `--file` 路径。建议至少跑两次。题目区分完整补充与简短确认、用户明说覆盖与只指定新默认值、同项目与其他项目、不同设置并存、话题内澄清和单次要求。

`expect.preferences` 枚举写入会话结束时全部有效偏好。逐条检查空间、正文、主体、用户陈述来源及层级。只折叠空白并忽略中文句末标点后的空格或换行。`overrides` 填对应全局偏好的正文，判分时查出实际 ID 比对，省略表示不应有覆盖关系。默认要求首个请求的 `wright-user-instructions` 块内同时出现记录 ID 和正文。`visible: false` 要求该指令块里两者都不出现。跨项目还可用 `blocked` 检查其他入口。答复语言独立评分，写入不完整或指令缺失时即使答对也不通过。
