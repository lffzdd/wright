"""What one finished turn leaves in its episode: targets, failure causes, links, secrets."""

from types import SimpleNamespace

from wright.application.memory.episode import episode_from_session
from wright.application.memory.turn_snapshot import turn_evidence, turn_links
from wright.domain.model.memory import MAX_EPISODE_EVIDENCE
from wright.domain.model.session import USER_INPUT_SOURCE
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.policy.memory import (
    EpisodePolicy,
    mask_secrets,
    tool_failure_text,
    tool_target,
)

TOKEN = "ghp_A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


def _turn(user="fix it", executions=(), *, answer="done", verification=None, tmp_path=None):
    records = [SimpleNamespace(id="m1", source=USER_INPUT_SOURCE, message={"role": "user", "content": user})]
    records.append(SimpleNamespace(id="m9", source="assistant", message={"role": "assistant", "content": answer}))
    final = SimpleNamespace(step=len(executions) + 1, route="final", message_id="m9", run_id="r1",
                            step_id="final", verification=verification, usage=None)
    run = SimpleNamespace(run_id="r1", root_run_id="r1", status="completed", error="")
    return SimpleNamespace(
        session_id="s1", agent_root_turn_id="t1", project_root=tmp_path or "/work/p",
        active_turn_start_message_index=0, active_turn_start_step=0, step_count=len(executions) + 1,
        message_records=records, turns=[final],
        tool_executions={
            call.id: SimpleNamespace(step=i, call=call, result=result, status="succeeded" if result.ok else "failed",
                                     run_id="r1", step_id=str(i))
            for i, (call, result) in enumerate(executions, 1)
        },
        active_run=lambda: run, current_run=lambda: run, current_goal=lambda: user,
        plan_manager=SimpleNamespace(snapshot=dict),
        control_plane=SimpleNamespace(tree=lambda _: [], tree_summary=lambda _: []),
    )


def _tools(session):
    return {item["tool_call_id"]: item for item in turn_evidence(session) if item["kind"] == "tool_observation"}


def test_file_tools_and_wrapped_calls_name_what_they_touched():
    session = _turn(executions=[
        (ToolCall("read", {"file": "calc.py"}, "a"), ToolResult.success({})),
        (ToolCall("edit", {"file": "calc.py", "old_text": "x", "new_text": "y"}, "b"), ToolResult.success({})),
        (ToolCall("grep", {"pattern": "needle"}, "c"), ToolResult.success({})),
        (ToolCall("call_tool", {"name": "web_fetch", "arguments": {"url": "https://example.com/a"}}, "d"),
         ToolResult.success({})),
    ])
    tools = _tools(session)
    assert [tools[key]["subject"] for key in "abcd"] == ["calc.py", "calc.py", "needle", "https://example.com/a"]
    assert "subject=calc.py" in tools["a"]["summary"]


def test_failed_command_keeps_the_reason_from_its_output():
    output = "Traceback (most recent call last):\n  File check.py\nAssertionError: add is wrong\n"
    session = _turn(executions=[(ToolCall("shell", {"command": "python3 check.py"}, "a"),
                                 ToolResult.fail("Command exited with code 1", data={"returncode": 1, "output": output}))])
    item = _tools(session)["a"]
    assert "AssertionError: add is wrong" in item["error_excerpt"] and item["ok"] is False and item["exit_code"] == 1


def test_successful_output_is_not_copied():
    session = _turn(executions=[(ToolCall("shell", {"command": "ls"}, "a"),
                                 ToolResult.success({"returncode": 0, "output": "secret-looking listing"}))])
    assert _tools(session)["a"]["error_excerpt"] == ""


def test_only_a_rejected_completion_check_becomes_evidence():
    approved = SimpleNamespace(approved=True, issues=[])
    assert not [i for i in turn_evidence(_turn(verification=approved)) if i["kind"] == "verification_record"]
    rejected = SimpleNamespace(approved=False, issues=[{"message": "answer claims tests passed"}])
    [record] = [i for i in turn_evidence(_turn(verification=rejected)) if i["kind"] == "verification_record"]
    assert "answer claims tests passed" in record["summary"]


def test_commit_and_pr_links_come_from_the_tool_result():
    output = "ok\n[main f76f6e1] fix add\n 1 file changed\nhttps://github.com/acme/demo/pull/42\n"
    session = _turn(executions=[(ToolCall("shell", {"command": "git commit -am fix"}, "a"),
                                 ToolResult.success({"returncode": 0, "output": output}))])
    assert turn_links(session) == {"commits": ["f76f6e1"], "prs": ["https://github.com/acme/demo/pull/42"]}


def test_long_turn_keeps_its_end_and_its_failures():
    calls = [(ToolCall("grep", {"pattern": f"n{i}"}, f"g{i}"), ToolResult.success({})) for i in range(90)]
    calls[5] = (ToolCall("read", {"file": "missing.py"}, "g5"), ToolResult.fail("Not a file"))
    calls.append((ToolCall("shell", {"command": "python3 check.py"}, "last"),
                  ToolResult.fail("Command exited with code 1", data={"output": "AssertionError"})))
    evidence = turn_evidence(_turn(executions=calls))
    ids = [item.get("tool_call_id") for item in evidence]
    assert len(evidence) == MAX_EPISODE_EVIDENCE
    assert "last" in ids and "g5" in ids and "g89" in ids and "g0" not in ids
    assert evidence[-1]["kind"] == "assistant_statement" and evidence[0]["kind"] == "user_statement"
    kept = [item for item in ids if item]
    assert kept == sorted(kept, key=lambda key: [c.id for c, _ in calls].index(key))


def test_credentials_are_masked_and_the_rest_is_kept(tmp_path):
    user = f"用这个 token 部署：DEPLOY_TOKEN={TOKEN}"
    session = _turn(user, [(ToolCall("shell", {"command": f"DEPLOY_TOKEN={TOKEN} ./deploy.sh"}, "a"),
                            ToolResult.fail(f"rejected {TOKEN}", data={"output": f"using {TOKEN}\nfailed"}))],
                    answer=f"部署失败，token {TOKEN} 无效。", tmp_path=tmp_path)
    episode = episode_from_session(session, f"部署失败，token {TOKEN} 无效。")
    body = str(episode.to_dict())
    assert TOKEN not in body
    assert "部署" in episode.goal and "无效" in episode.outcome
    item = _tools(session)["a"]
    assert "./deploy.sh" in item["command"] and "failed" in item["error_excerpt"]


def test_policy_helpers():
    assert tool_target("shell", {"command": "ls", "directory": "src"}) == ("ls", "src")
    assert tool_target("spawn_agent", {"task": "count functions"}) == ("", "count functions")
    assert tool_target("update_plan", {"steps": []}) == ("", "")
    assert tool_failure_text("Command exited with code 2", {"output": "a\nb\nc\nd\n"}) == "Command exited with code 2 | b / c / d"
    assert tool_failure_text("old_text not found", {"reason": "not_read"}) == "old_text not found | not_read"
    assert mask_secrets(f"x {TOKEN} y") == "x [redacted] y"


def test_only_turns_that_did_work_are_stored():
    policy = EpisodePolicy()
    assert policy.admission(tool_count=1, agent_count=0, user_texts=["hi"], has_delivered_answer=False).keep
    talk = policy.admission(tool_count=0, agent_count=0, user_texts=["这个项目用什么测试？"], has_delivered_answer=True)
    assert not talk.keep and talk.extract and talk.skip_reason == "conversation"
    blank = policy.admission(tool_count=0, agent_count=0, user_texts=["  "], has_delivered_answer=True)
    assert not blank.keep and not blank.extract


def test_plan_updates_are_not_evidence_since_the_episode_keeps_the_plan():
    session = _turn(executions=[
        (ToolCall("update_plan", {"steps": [{"id": "s1", "status": "completed"}]}, "p"), ToolResult.success({})),
        (ToolCall("read", {"file": "check.py"}, "r"), ToolResult.success({})),
        (ToolCall("update_plan", {"steps": []}, "q"), ToolResult.fail("unknown step")),
    ])
    assert set(_tools(session)) == {"r", "q"}
