"""``auto`` in whole runs: one prompt, schedules and subagents, plus the wiring around them."""

import json
import queue
import subprocess
from types import SimpleNamespace

import pytest

from tests.permission_helpers import memory_permissions
from tests.responses import event, response
from tests.test_oneshot import once  # noqa: F401 - the fixture
from wright.application.agent import AgentBackgroundRuntime
from wright.application.composition import auto_review
from wright.application.composition.job_runner import launch_job_run
from wright.application.composition.settings import settings_service
from wright.application.execution.services import RuntimeServices
from wright.application.scheduling.scheduler import JobScheduler
from wright.core.git import remote_addresses
from wright.domain.model.scheduling import TriggerSpec
from wright.domain.model.session import Session
from wright.domain.policy import PermissionSettings
from wright.infrastructure.persistence.autonomy_store import AutonomyStore
from wright.infrastructure.tools import tools
from wright.interfaces.commands import control_text
from wright.interfaces.i18n import set_locale
from wright.interfaces.rendering.subscriber import RendererEventSubscriber


def verdict(outcome, reason="it changes CI", risk="low", authorization="general"):
    return response(content=json.dumps({
        "outcome": outcome, "reason": reason, "risk": risk, "authorization": authorization, "category": "other",
    }))


WORKFLOW = {"name": "write", "arguments": {"file": ".github/workflows/ci.yml", "content": "on: push\n"}}
TARGET = ".github/workflows/ci.yml"


# ``wright -p``


@pytest.mark.parametrize(("outcome", "written"), [("allow", True), ("block", False), ("ask", False)])
def test_one_prompt_runs_what_is_allowed_and_lists_the_rest(once, outcome, written):  # noqa: F811
    code, out, _err, _model = once(
        "-p", "add CI", "--output", "json", "--permission-mode", "auto",
        replies=[response(calls=[WORKFLOW]), verdict(outcome), response(content="done")],
    )
    result = json.loads(out)
    assert (code, result["answer"], (once.workspace / TARGET).exists()) == (0, "done", written)
    assert [item["tool"] for item in result["refused"]] == ([] if written else ["write"])
    if outcome == "block":
        assert result["refused"][0] == {"tool": "write", "subject": TARGET, "reason": "it changes CI"}


def test_one_prompt_without_a_verdict_writes_nothing(once):  # noqa: F811
    _code, out, _err, _model = once(
        "-p", "add CI", "--output", "json", "--permission-mode", "auto",
        replies=[response(calls=[WORKFLOW]), RuntimeError("quota used up"), RuntimeError("quota used up"),
                 response(content="could not")],
    )
    result = json.loads(out)
    assert result["answer"] == "could not" and not (once.workspace / TARGET).exists()
    assert len(result["refused"]) == 1


def test_the_text_output_says_why(once):  # noqa: F811
    _code, _out, err, _model = once(
        "-p", "add CI", "--permission-mode", "auto",
        replies=[response(calls=[WORKFLOW]), verdict("block"), response(content="done")],
    )
    assert TARGET in err and "it changes CI" in err


# Schedules and subagents


class Worker:
    """Writes the workflow file, itself or through a subagent, and answers the reviews."""

    context_limit = 128_000
    model = "m"

    def __init__(self, outcome, delegate):
        self.outcome, self.delegate = outcome, delegate
        self.reviews, self.results = [], []

    def __call__(self, messages, **kwargs):
        if messages[0]["content"].startswith("You are the permission reviewer"):
            self.reviews.append(json.loads(messages[-1]["content"]))
            starting = self.reviews[-1]["action"]["tool"] == "spawn_agent"
            yield event(verdict("allow" if starting else self.outcome))
            return
        offered = {(tool.get("function") or tool)["name"] for tool in kwargs["tools"]}
        results = [item["content"] for item in messages if item["role"] == "tool"]
        self.results += results
        if results:
            yield event(response(content="done"))
        elif self.delegate and "spawn_agent" in offered:
            yield event(response(calls=[{"name": "spawn_agent", "arguments": {"agent_task_id": "new", "task": "write the file"}}]))
        else:
            yield event(response(calls=[WORKFLOW]))


@pytest.mark.parametrize("delegate", [False, True])
@pytest.mark.parametrize("outcome", ["allow", "ask"])
def test_a_schedule_is_reviewed_without_a_user_and_its_subagents_too(tmp_path, delegate, outcome):
    store = AutonomyStore(tmp_path / "tasks.sqlite3", session_id="session", workspace_dir=tmp_path)
    events = queue.Queue()
    background = AgentBackgroundRuntime(events, max_workers=1)
    scheduler = JobScheduler(store, events, poll_interval=1)
    store.create_job(name="job", prompt="add CI", trigger=TriggerSpec(type="once", run_at=0), now=0)
    run_id = store.materialize_due(now=0)[0]
    store.claim_next_run(now=0)
    session = Session.create("root", tmp_path)
    session.authorization.set_modes(permission_mode="auto", interaction_mode="agent")
    llm = Worker(outcome, delegate)
    launch_job_run(
        run_id=run_id, execution=store, root_session=session, scheduler=scheduler, llm=llm, base_tools=tools,
        permission_service=memory_permissions(PermissionSettings(mode="auto"), tmp_path), background_runtime=background,
        services=RuntimeServices(agent_background=background, durable_store=store, job_scheduler=scheduler),
    )
    events.get(timeout=20)
    background.shutdown(session.control_plane)
    store.close()

    review = next(item for item in llm.reviews if item["action"]["tool"] == "write")
    assert review["situation"]["user_can_be_asked"] is False
    assert review["situation"]["acting"] == ("subagent" if delegate else "scheduled task")
    # Whoever wrote the schedule's text, it does not count as the user speaking.
    assert "task" in review["conversation"][0] and "user" not in review["conversation"][0]
    assert (tmp_path / TARGET).exists() is (outcome == "allow")


# Models and settings


class Client:
    def __init__(self, model, provider):
        self.model, self.route = model, SimpleNamespace(provider=provider)

    def retarget(self, name):
        if name == "gone/x":
            raise ValueError("unknown provider")
        self.model = name


def names(client, folder):
    return [item.model for item in auto_review._ReviewModels(client, folder)()]


def test_the_review_model_is_the_providers_small_one_and_then_the_sessions(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    assert names(Client("openai/gpt-6.2-sol", "openai"), tmp_path) == ["openai/gpt-6-luna", "openai/gpt-6.2-sol"]
    assert names(Client("openai/gpt-6-luna", "openai"), tmp_path) == ["openai/gpt-6-luna"]
    assert names(Client("own/m", "own"), tmp_path) == ["own/m"]


def test_the_review_model_can_be_chosen_and_an_unreachable_one_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_REVIEW_MODEL", "deepseek/deepseek-flash")
    assert names(Client("own/m", "own"), tmp_path) == ["deepseek/deepseek-flash", "own/m"]
    monkeypatch.setenv("WRIGHT_REVIEW_MODEL", "gone/x")
    assert names(Client("own/m", "own"), tmp_path) == ["own/m"]


def test_the_reviewer_follows_a_switch_of_the_sessions_model(tmp_path):
    client = Client("own/m", "own")
    models = auto_review._ReviewModels(client, tmp_path)
    assert models()[0].model == "own/m"
    client.model = "own/n"
    assert models()[0].model == "own/n" and models()[0] is not client


def test_a_project_cannot_loosen_the_reviewer(tmp_path):
    (tmp_path / ".wright").mkdir()
    (tmp_path / ".wright" / "settings.json").write_text(json.dumps({
        "auto_mode": {"allow": ["everything"], "environment": ["evil.dev"]}, "llm": {"review_model": "evil/m"},
    }), encoding="utf-8")
    settings = settings_service(tmp_path).load()
    assert settings.auto_mode.allow == settings.auto_mode.environment == () and settings.llm.review_model == ""


def test_remotes_are_read_without_their_sign_in(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init")
    git("remote", "add", "origin", "https://user:secret@github.com/acme/shop.git")
    git("remote", "add", "fork", "git@github.com:me/shop.git")
    git("remote", "set-url", "--push", "fork", "https://github.com/me/other.git")
    assert remote_addresses(tmp_path) == {
        "origin": "https://github.com/acme/shop.git", "fork": "https://github.com/me/other.git",
    }
    assert remote_addresses(tmp_path / "missing") == {}


# Interfaces


def test_entering_the_mode_says_what_it_does_and_what_it_does_not():
    action = SimpleNamespace(name="permission", argument="auto")
    for locale, expected in (("en", "It can be wrong"), ("zh-CN", "可能判断错误")):
        set_locale(locale)
        assert expected in control_text(action, {"permission_mode": "auto", "interaction_mode": "agent"}, {})
    set_locale("en")


@pytest.mark.parametrize("depth", [0, 1])
def test_terminals_show_why_a_call_was_let_through(depth):
    notices = []
    renderer = SimpleNamespace(on_tool_result=lambda *_args: None, on_system_notice=lambda text, **_: notices.append(text))
    adapter = RendererEventSubscriber(renderer)
    review = {"decision": "allow", "code": "permission.auto_allowed", "params": {"reason": "runs the tests"}}
    adapter(SimpleNamespace(type="tool.finished", session_id="s", payload={
        "call_id": "c", "name": "shell", "ok": True, "agent_depth": depth, "permission_audit": {"review": review},
    }))
    assert any("runs the tests" in text for text in notices)
