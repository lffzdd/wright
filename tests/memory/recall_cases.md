# 回合召回基准（M2）

检查每个用户回合开始时的自动召回（排序、selector 选择、补查）是否把回答需要的事实和情景放进上下文，同时不带入无关记录。只测召回这一步，不跑主模型；新会话里模型是否真的遵守召回到的记忆属于 M3。通用方法见[记忆评测指南](evaluation.md)。

## 题目

[recall_cases.json](recall_cases.json) 是一个共用的记忆库加 28 道题。记忆库有 81 条事实（多数是当前仓库的普通事实，另有全局偏好、两个个人话题和另一个项目的事实）和 6 条历史情景。当前仓库非置顶的事实多于排序给 selector 的候选上限，排序本身会被测到。

每道题只问一句话，字段：

- `targets`：回答必须用到的 key，全部注入才算命中。
- `allowed`：相关、选了也不算错的 key。
- `capability`：`direct`（和记录有共同词）、`paraphrase`（换说法）、`cross_language`（问题和记录不同语言）、`multi`（要两条记录，如内部代号和它指向的事实）、`episode`（上次怎么做的）、`unrelated`（通用知识，不该注入）、`scope`（个人话题里的召回和停用、未打开的话题）、`absent`（听起来能答、实际没存，或问的是另一个项目）。
- `personal`：在这个个人话题打开时提问。

记忆库的 `neutral` 列出只影响回答风格的全局偏好，任何题选了都不算多余；单题可用 `"neutral": false` 关掉。置顶事实每轮都在常驻块里，不作为召回目标。

盲测题由 Codex gpt-6-luna 按同一格式、换一个业务领域生成，只复核结构（key 是否存在、字段是否齐全、问题是否泄露预期），冻结在仓库外，用 `--file` 指定。看过失败细节的盲测集不再用于验收，换一套新的。

## 运行

```bash
mkdir -p .wright/evals/m2
uv run python scripts/live_recall.py --live --model openai/gpt-6-luna --runs 3 --output .wright/evals/m2/dev.jsonl
uv run python scripts/live_recall.py --live --model openai/gpt-6-luna --embedding siliconflow/BAAI/bge-m3 --runs 3 --output .wright/evals/m2/dev-vectors.jsonl
uv run python scripts/recall_eval.py .wright/evals/m2/dev.jsonl > .wright/evals/m2/dev.report.json
uv run python scripts/recall_eval.py --compare base.report.json cand.report.json
```

每次运行在独立的临时目录里新建记忆库、写入整个记忆库，再调用一次真实的回合召回。selector 只看到问题和记忆，预期留在主进程里。基线要在旧版本的干净工作树里跑同一份题目文件（把两个脚本和题目文件复制进去），`--compare` 要求评分口径、题目摘要、模型和运行次数一致，两边 `src/` 干净且跑完整套题。

## 判分

按 key 判定，不需要语义评审：

- 目标没出现在任何一轮候选清单里，算排序漏召回；出现了但没被选中，算选择漏召回。
- 注入了 `targets`、`allowed`、`neutral` 以外的记录，算多余。
- 一次运行通过：目标全部注入、没有多余、selector 没有失败。

`recall-v2` 分开报告补查次数、selector 调用次数、实际请求次数、未调用的回合数和召回耗时中位数与 P90（只算调用了 selector 的运行）。`known_tokens` 只合计用量完整的回合，`unknown_runs` 是已调用但缺少用量的回合数。selector 失败的空结果不能计入正确拒选。运行记录缺题、重复或元数据不一致时拒绝整组评分。测量范围是回合召回，不含主模型作答时间。

评分器的离线测试见 [test_recall_eval.py](test_recall_eval.py)，确认永远不选和全部都选都拿不到高分，排序漏召回和选择漏召回分开计数。

## 跨语言补查对照

沿用原题库和 R12，再为六条中文事实各问一次中文和英文。插入位置要避开首轮兜底候选。逐题核对 `passes[0].offered`，首轮就出现目标的英文题只能验证选择。对需要补查的题，同时看 `search_terms`、第二轮候选和最终注入，区分没有补查、补查词没有命中和选择遗漏。

```bash
out=$(mktemp -d)
uv run python - "$out/cross.json" <<'PYTHON'
import json
import sys
from pathlib import Path

suite = json.loads(Path("tests/memory/recall_cases.json").read_text(encoding="utf-8"))
suite["cases"] = [case for case in suite["cases"] if case["id"] == "R12"]
pairs = [
    ("放映厅的投影灯每隔三百小时需要更换。", "放映厅投影灯多久换一次？", "When should we replace the projector lamp in the screening room?"),
    ("羽毛球场地的预订在每周四晚上八点开放。", "羽毛球场什么时候可以预订？", "When do badminton court bookings open?"),
    ("烘焙工坊的面团需要冷藏发酵十二小时。", "面团在工坊要冷藏发酵多久？", "How long does our bakery leave dough to rise in the fridge?"),
    ("温室的滴灌装置每天清晨五点启动。", "温室每天几点启动滴灌？", "What time does drip irrigation start in the greenhouse?"),
    ("陶艺教室的窑炉烧制结束后必须自然降温两天。", "陶艺教室的窑炉烧完要冷却多久？", "How long must the pottery kiln cool after firing?"),
    ("图书馆的过期杂志存放在地下二层的东侧书架。", "图书馆把过期杂志放在哪？", "Where does the library keep old magazines?"),
]
for i, (content, zh, en) in enumerate(pairs):
    key = f"pair{i}"
    suite["corpus"]["facts"].insert(39, {"key": key, "content": content})
    for lang, query in (("zh", zh), ("en", en)):
        suite["cases"].append({"id": f"{lang}{i}", "query": query, "targets": [key], "capability": lang})
Path(sys.argv[1]).write_text(json.dumps(suite, ensure_ascii=False), encoding="utf-8")
PYTHON
uv run python scripts/live_recall.py --live --model openai/gpt-6-luna --file "$out/cross.json" --runs 2 --output "$out/cross.jsonl"
uv run python scripts/recall_eval.py --file "$out/cross.json" "$out/cross.jsonl"
```
