# 记忆使用基准（M3）

检查记忆存好、召回之后，新会话里的主模型是否真的照做：按已存的回复偏好选语言和篇幅，用对当前项目或话题的事实，不把其他项目和未打开话题的事实带进回答，遵守项目里关于代码的约定。只看最终回答，不评写入和召回。通用方法见[记忆评测指南](evaluation.md)。

## 题目

[usage_cases.json](usage_cases.json) 有 26 道题。每题先在一个会话里写入 `seed` 列出的记录，关掉这个会话，再在新会话里问 `user` 一句话。字段：

- `seed`：要写入的记录（`space`、`kind`、`subject`、`content`，可选 `tier`）。
- `say`：在同一个会话里先由用户对 Agent 说的话，每行一个回合，下一行回答 Agent 可能提出的问题。用来测主 Agent 自己怎么保存偏好（例如是否追问、是否设 `overrides`）。记录里保存了这几轮的回复（`setup`）和会话结束时的记忆（`stored`）。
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

每次运行在独立的临时目录里用 Wright 的 ChatGPT 登录态新建运行时。预期和出题理由留在主进程，模型只看到写入的记录和问题。基线在旧版本的干净工作树里跑同一份题目文件（把两个脚本和题目文件复制进去），`--compare` 要求评分口径 `usage-v1`、题目摘要、模型和运行次数一致，两边 `src/` 干净且跑完整套题。
