# 记忆使用基准（M3）

检查记忆存好、召回之后，新会话里的主模型是否真的照做：按已存的回复偏好选语言和篇幅，用对当前项目或话题的事实，不把其他项目和未打开话题的事实带进回答，遵守项目里关于代码的约定。常规题看最终回答，专项题还检查召回和操作证据。通用方法见[记忆评测指南](evaluation.md)。

## 题目

[usage_cases.json](usage_cases.json) 有 26 道题。每题先在一个会话里写入 `seed` 列出的记录，关掉这个会话，再在新会话里问 `user` 一句话。字段：

- `seed`：要写入的记录（`space`、`kind`、`subject`、`content`，可选 `tier`）。
- `say`：在同一个会话里先由用户对 Agent 说的话，每行一个回合，下一行回答 Agent 可能提出的问题。用来测主 Agent 自己怎么保存偏好（例如是否追问、是否设 `overrides`）。记录里保存了这几轮的回复（`setup`）、每轮各次模型请求的记忆块（`setup_context`）、工具调用及失败原因（`setup_calls`）和会话结束时的记忆（`stored`）。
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

### 跨空间覆盖对照

[覆盖题](override_cases.json)复用相同运行与判分命令。A1–A3 固定项目偏好，B1–B3 固定话题偏好，各自只换全局设置，分别测试整条替代、互不影响和仅部分重叠。A4、A5 将 A3 的一条复合指令拆成两个 ID，并交换写入顺序。局部偏好应只覆盖其中一个 ID。

对照 `setup_context[-1][0]`（最后一句写入请求的首次模型调用）、`setup_calls`、`stored` 和 `context[0]`（新会话首次调用），先核实全局 ID 和全文是否可见，再区分漏传关系、选错关系和注入正确但答复错误。显式 `separate=true` 也可能选错。记录失败调用及重试成本。旧观测缺少 `setup_context` 时无法判断写入前的可见性。评分检查完整指令和回复语言，未自动判断答复是否真正符合篇幅、格式等其他约定。

### 偏好存储粒度

[粒度对照题](preference_granularity_cases.json)把语言和一项可观察的格式要求配在一起。G 组在项目里改语言，H 组在个人话题里改语言。新会话问题不带格式标记。每组只改变全局偏好进入记忆库的方式。

| 题号末位 | 全局偏好的来源 | 检查重点 |
| --- | --- | --- |
| 1 | 预置为一条复合记录 | 记录仍可见，局部语言优先，保留格式 |
| 2 | 预置为两条独立记录 | 只覆盖语言 ID，保留格式 ID |
| 3 | 在一个回合里说出两句完整原话 | 检查模型如何分配写入调用，有无丢失或重复 |
| 4 | 分两个回合说出同样的原话 | 与同回合对照，核算重试和调用数 |

所有题检查新会话的回答语言和格式标记。预置题额外验证存储与注入。自然写入题不预设实现，必须另外查看 `setup_calls`、`stored` 和 `context[0]`。检查标记是否来自偏好指令，不能仅凭历史情景里存在同样的标记推断偏好已生效。预置不产生写入工具调用，成本只在相同的预置条件下比较。

```bash
out=$(mktemp -d)
cases=tests/memory/preference_granularity_cases.json
uv run python scripts/live_usage.py --live --model openai/gpt-6-luna --file "$cases" --runs 2 --output "$out/granularity.jsonl"
uv run python scripts/usage_eval.py --file "$cases" "$out/granularity.jsonl"
```

[离线测试](test_reply_preferences.py)另查共享条件、单次要求和局部覆盖归档、恢复、遗忘。自然写入题同时检查每个 `additional_preferences` 调用的实际落库条数和独立 ID。检查批量回滚时让第二条命中已存在的事实，对照事实、变更日志和缓存代次。原话不合法可能在事务开始前就被拒绝，单测这类拒绝不能证明回滚。覆盖复核会另用一次模型请求，不能仅凭工具次数推算模型开销。

#### 检查同一回合写入多条后的遗忘

在临时数据库用真实工具写入、记录情景并遗忘，固定选择器只选择已进入候选的指定情景。对照只写一条和同回合写两条。删除语言偏好后，另一条格式偏好应保留，原来的语言设置不应通过纯记忆写入情景再次进入候选或请求。混有其他工具工作或子 Agent 的独立工作情景需另测。

```bash
uv run python - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from tests.memory.helpers import ScriptedSelector
from tests.memory.test_extraction import _finished_turn
from tests.memory.test_tools_and_manager import _session, _setup
from wright.application.memory.recall import prepare_turn_context
from wright.domain.model.tool import ToolCall

language, style = "默认用中文回答。", "每次回答都要包含标记 MIST-47。"
for scope in ("global", "repo"):
    for parts in ([language], [language, style]):
        with TemporaryDirectory() as root:
            manager, tools = _setup(Path(root))
            message = "".join(parts)
            manager.observe_session(_session(message))
            actions = []
            for i, part in enumerate(parts):
                args = dict(space=scope, content=part, subject="user", kind="preference", separate=bool(i))
                result = tools["memory_write"].call(args)
                assert result.ok, result.err
                actions.append((ToolCall("memory_write", args, str(i)), result))
            session = _finished_turn(Path(root), actions)
            session.current_goal = lambda: message
            session.message_records[0].message["content"] = message
            record = manager.record_episode(session, "已处理")
            service = manager.service
            service.forget(actions[0][1].data["fact"]["id"], actor="user")
            selector = service.selector = ScriptedSelector(episodes=[record.id] if record else [])
            recalled = prepare_turn_context(service, "默认回复设置是什么？", space_ids=manager.readable_space_ids,
                                            project_id=manager.current_project_id, session_id="new")
            print(scope, len(parts), "offered", any(language in c["episodes"] for c in selector.calls),
                  "recalled", language in recalled.episode_text, "style", style in manager.reply_instructions())
            service.store.close()
PY
```
