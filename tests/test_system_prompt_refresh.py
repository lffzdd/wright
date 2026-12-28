"""The system prompt follows the current tools and memory, not the session's creation.

A session stores its first system prompt. When it is resumed with other tools
or with memory turned off, the request must describe what is there now.
"""

from __future__ import annotations

import pytest

from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.application.composition.memory_assembly import (
    assemble_memory_manager,
    memory_tools,
)
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolAccess, ToolResult
from wright.domain.model.tool_definition import Tool


class _Model:
    """Answers every request at once and keeps what was sent."""

    context_limit = 100_000

    def __init__(self):
        self.requests: list[list[dict]] = []

    def __call__(self, messages, *, tools):
        self.requests.append(list(messages))
        yield event(response(content="ok"))


def _tool(name: str) -> Tool:
    return Tool(
        name=name,
        description=f"Does {name}",
        parameters={"type": "object", "properties": {}},
        call=lambda args, runtime: ToolResult.success(),
        access_descriptor=lambda args: ToolAccess.internal_read(),
    )


def _sent_system(llm: _Model) -> str:
    [system] = [message for message in llm.requests[-1] if message.get("role") == "system"]
    return system["content"]


def _stored(session: Session) -> str:
    return next(record.message["content"] for record in session.message_records if record.message.get("role") == "system")


def test_a_new_session_sends_the_prompt_it_stored(tmp_path):
    llm = _Model()
    session = Session.create("fresh", tmp_path)
    create_agent(llm, [_tool("read")], session).run("hi")
    assert _sent_system(llm) == _stored(session)


def test_a_resumed_session_drops_memory_turned_off_since(tmp_path):
    manager = assemble_memory_manager(None, directory=tmp_path / "memory")
    session = Session.create("resumed", tmp_path)
    create_agent(_Model(), [_tool("read"), *memory_tools(manager)], session, memory=manager)
    assert "memory_write" in _stored(session)

    llm = _Model()
    create_agent(llm, [_tool("read")], session, memory=None).run("hi")
    sent = _sent_system(llm)
    assert "memory_write" not in sent
    assert manager.instructions().strip()[:40] not in sent
    # The stored record is history and stays as it was.
    assert "memory_write" in _stored(session)


def test_a_resumed_session_lists_tools_added_since(tmp_path):
    session = Session.create("grown", tmp_path)
    create_agent(_Model(), [_tool("read")], session)
    llm = _Model()
    create_agent(llm, [_tool("read"), _tool("grep")], session).run("hi")
    assert "grep" in _sent_system(llm)
    assert "grep" not in _stored(session)


def test_memory_written_mid_session_leaves_the_prompt_prefix_alone(tmp_path):
    from types import SimpleNamespace

    from wright.domain.model.session import USER_AUTHORED_SOURCES

    user_source = min(USER_AUTHORED_SOURCES)

    manager = assemble_memory_manager(None, directory=tmp_path / "memory")
    manager.bind_project(tmp_path)
    tools = {tool.name: tool for tool in memory_tools(manager)}
    llm = _Model()
    agent = create_agent(llm, [_tool("read"), *tools.values()], Session.create("m", tmp_path), memory=manager)
    agent.run("hi")
    before = _sent_system(llm)

    said = SimpleNamespace(source=user_source, message={"role": "user", "content": "记住：回答一律用中文"})
    manager.observe_session(SimpleNamespace(active_turn_start_message_index=0, message_records=[said]))
    written = tools["memory_write"].call(
        {"content": "回答一律用中文", "kind": "preference", "subject": "user", "space": "global", "pin": True}, None,
    )
    assert written.ok, written.err
    agent.run("again")
    assert _sent_system(llm) == before
    # A reply default follows the user's message as a reminder, from the next turn on.
    last = llm.requests[-1][-1]
    assert last["role"] == "user" and "回答一律用中文" in last["content"]
    assert "wright-user-instructions" in last["content"]
    fresh = _Model()
    create_agent(fresh, [_tool("read"), *tools.values()], Session.create("n", tmp_path), memory=manager).run("hi")
    assert "回答一律用中文" not in _sent_system(fresh)
    assert "回答一律用中文" in fresh.requests[-1][-1]["content"]


def test_the_prompt_names_the_environment_and_only_tools_that_exist(tmp_path):
    from wright.application.agent.system_prompt import describe_environment

    llm = _Model()
    create_agent(llm, [_tool("read"), _tool("shell")], Session.create("env", tmp_path)).run("hi")
    sent = _sent_system(llm)
    assert "# Environment" in sent
    assert f"- Working directory: {tmp_path}" in sent
    assert "- Not a git checkout" in sent

    import subprocess
    subprocess.run(["git", "init", "-q", "-b", "trunk", str(tmp_path)], check=True)
    assert "- Git branch: trunk" in describe_environment(tmp_path)


@pytest.mark.parametrize(("programs", "line"), [
    (["python3", "uv", "node"], "- Installed: python3 (there is no python), uv, node\n"),
    (["python", "python3"], "- Installed: python, python3\n"),
    (["node", "corepack"], "- Installed: node, pnpm (as corepack pnpm), yarn (as corepack yarn)\n"),
    (["node", "pnpm", "corepack"], "- Installed: node, pnpm, yarn (as corepack yarn)\n"),
    ([], None),
])
def test_the_prompt_names_the_programs_that_are_installed(tmp_path, monkeypatch, programs, line):
    from wright.application.agent import system_prompt

    monkeypatch.setattr(system_prompt.shutil, "which", lambda name: f"/bin/{name}" if name in programs else None)
    described = system_prompt.describe_environment(tmp_path)
    assert line in described if line else "Installed" not in described


def test_branch_is_read_from_head_in_a_checkout_and_a_linked_worktree(tmp_path):
    from wright.application.workspace.git_status import current_branch

    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/feature/x\n", encoding="utf-8")
    assert current_branch(repo / "src") == "feature/x"
    linked = tmp_path / "linked"
    linked.mkdir()
    (tmp_path / "meta").mkdir()
    (tmp_path / "meta" / "HEAD").write_text("0123abcd\n", encoding="utf-8")
    (linked / ".git").write_text("gitdir: ../meta\n", encoding="utf-8")
    assert current_branch(linked) == "HEAD"
    assert current_branch(tmp_path / "elsewhere") is None


def test_a_turn_that_pauses_memory_sends_no_reply_defaults(tmp_path):
    from tests.memory.helpers import write

    manager = assemble_memory_manager(None, directory=tmp_path / "memory")
    manager.bind_project(tmp_path)
    write(manager.service, "回答一律用中文", kind="preference", subject="user", space="global")
    llm = _Model()
    agent = create_agent(llm, [_tool("read")], Session.create("p", tmp_path), memory=manager)
    agent.run("这一轮不要使用记忆，直接回答：什么是 mutex？")
    assert all("回答一律用中文" not in str(message.get("content")) for message in llm.requests[-1])
    agent.run("什么是 mutex？")
    assert "回答一律用中文" in llm.requests[-1][-1]["content"]
