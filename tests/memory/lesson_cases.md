# 经验基准

检查从一次工作里提炼出的经验，能不能让下一次类似的工作做得更好。通用方法见[记忆评测指南](evaluation.md)。

[lesson_cases.json](lesson_cases.json) 每题先做 `first`，把项目文件恢复原样，再在新会话里做 `then`。第二次工作从同一份先行经历出发，做三遍：

- `none`：没有任何记忆。
- `episode`：只有原始经历和提炼出的事实，去掉经验。
- `lesson`：带上经验。

后两种情况都混入 [lesson_history.json](lesson_history.json) 里 24 条无关的旧经历，要靠召回找到对的那条。三遍只有记忆不同，看 `lesson` 和 `episode` 的差别才知道经验值多少，和 `none` 比只能说明记忆有用。

- P01、P03 的答案光读代码看不出来，要试了才知道。P02、P04 的答案来自用户的纠正，P04 在文件里没有任何依据。
- N01 是对照：先行工作与第二次无关，三遍都不应召回。
- `check` 查文件内容（`contains`、`absent`、`any`）和是否成功运行过某条命令（`called`）。模型看不到。

```bash
uv run python scripts/live_lessons.py --live --runs 3 --jobs 10 --output .wright/evals/lessons.jsonl
uv run python scripts/live_lessons.py --report .wright/evals/lessons.jsonl
```

读结果时先看 `passed` 和 `recalled`，再看调用次数和 token。每题 3 次只能看出明显的好坏，差一两次调用在误差之内。`first.lessons` 是写下的经验原文，要逐条读：是否照抄了命令、有没有把猜测写成事实。
