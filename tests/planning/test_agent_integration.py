
from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.domain.model.session import Session
from wright.infrastructure.tools.plan_tools import update_plan_tool


class PlanningLLM:
    context_limit = 128_000

    def __init__(self):
        self.calls = 0
        self.seen_messages = []

    def __call__(self, messages, **kwargs):
        self.seen_messages.append(list(messages))
        self.calls += 1
        if self.calls == 1:
            content = response(content=None, calls=[
                        {
                            "name": "update_plan",
                            "arguments": {
                                "objective": "完成复杂任务",
                                "steps": [
                                    {"title": "检查", "status": "pending"},
                                    {"title": "实现", "status": "pending"},
                                    {"title": "验证", "status": "pending"},
                                ],
                            },
                        }
                    ])
        else:
            content = response(content="计划已建立", calls=[])
        yield event(content=content)


def test_a_new_plan_only_adds_to_the_request(tmp_path):
    llm = PlanningLLM()
    session = Session.create("task", tmp_path)
    agent = create_agent(
        llm,
        [update_plan_tool],
        session,
    )

    answer = agent.run("处理这个复杂任务")

    assert answer == "计划已建立"
    assert len(llm.seen_messages) == 2
    # 模型自己写的计划已经在历史里：不再重复，请求只在末尾追加，缓存才能命中。
    first, second = llm.seen_messages
    assert second[:len(first)] == first
    assert [message["role"] for message in second[len(first):]] == ["assistant", "tool"]
    assert "完成复杂任务" in str(second[-2]["tool_calls"])
    assert not any("<system-reminder>" in str(message.get("content", "")) for message in [*first, *second])

    # reminder 是每轮临时 wire 状态，不复制进持久 transcript。
    assert not any(
        "<system-reminder>" in str(record.message.get("content", ""))
        for record in session.message_records
    )


class TwoTurnLLM:
    context_limit = 128_000

    def __init__(self):
        self.calls = 0
        self.seen_messages = []

    def __call__(self, messages, **kwargs):
        self.seen_messages.append(list(messages))
        self.calls += 1
        if self.calls == 1:
            content = response(content=None, calls=[{
                "name": "update_plan",
                "arguments": {
                    "objective": "迁移配置",
                    "steps": [
                        {"title": "改代码", "status": "in_progress"},
                        {"title": "补测试", "status": "pending"},
                    ],
                },
            }])
        else:
            content = response(content="好的", calls=[])
        yield event(content=content)


def test_unfinished_plan_survives_into_the_next_user_turn(tmp_path):
    llm = TwoTurnLLM()
    session = Session.create("task", tmp_path)
    agent = create_agent(llm, [update_plan_tool], session)

    agent.run("开始迁移")
    agent.run("顺便问一下，这个配置在哪？")

    assert session.plan_manager.carried
    assert [step["title"] for step in session.plan_manager.snapshot()["steps"]] == ["改代码", "补测试"]
    last_request = llm.seen_messages[-1]
    assert "earlier turn" in last_request[-1]["content"]
    assert '"title": "改代码"' in last_request[-1]["content"]
