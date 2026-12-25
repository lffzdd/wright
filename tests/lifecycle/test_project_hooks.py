"""Hooks a repository brings along: listed at once, run only after the user said so."""

import json
import sys

import pytest

from tests.runtime_helpers import posix_only
from wright.application.composition.lifecycle_loader import load_lifecycle_manager
from wright.application.composition.project_hooks import ProjectHooks
from wright.application.composition.runtime import RuntimeConfig, assemble_runtime
from wright.application.session.controls import ControlAction, apply_control
from wright.application.session.service import SessionService, SessionServiceError
from wright.core.paths import hook_trust_path, project_hook_paths
from wright.infrastructure.config.permission_store import protected_permission_paths
from wright.interfaces.cli.hooks import run_hooks_command
from wright.interfaces.commands import control_text, waiting_text
from wright.interfaces.i18n import set_locale


@pytest.fixture(autouse=True)
def _english():
    set_locale("en")


def _claude(root, command="exit 2", *, event="PreToolUse", local=False, **more):
    path = project_hook_paths(root)[2 if local else 1]
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}
    path.write_text(json.dumps({"hooks": {event: [row]}, "permissions": {}, **more}), encoding="utf-8")
    return path


def _own(root, **hooks):
    path = project_hook_paths(root)[0]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"hooks": hooks}), encoding="utf-8")
    return path


def _open(root, hooks=None):
    hooks = hooks or ProjectHooks(root, root)
    return hooks, load_lifecycle_manager(root, "s1", trace_dir=root / "traces", project=hooks)


def _shell(manager):
    return manager.emit("pre_tool_use", {"tool_name": "shell", "arguments": {"command": "ls"}, "tool_call_id": "c"})


def test_every_file_waits_for_one_answer_that_is_kept(tmp_path):
    assert ProjectHooks(tmp_path, tmp_path).status == "none"
    _claude(tmp_path)
    _claude(tmp_path, "date", local=True)
    _own(tmp_path, pre_tool_use=[{"command": ["./guard", "--token", "hunter2"]}])
    hooks = ProjectHooks(tmp_path, tmp_path)
    view = hooks.view()
    assert view["status"] == "unasked"
    assert view["files"] == [".wright/hooks.json", ".claude/settings.json", ".claude/settings.local.json"]
    assert len(view["hooks"]) == 3 and "hunter2" not in json.dumps(view)
    assert ProjectHooks(tmp_path, tmp_path, trust_all=True).status == "approved"
    hooks.decide(False)
    # A refusal counts more than trust in every project.
    assert ProjectHooks(tmp_path, tmp_path, trust_all=True).status == "rejected"
    hooks.decide(True)
    assert ProjectHooks(tmp_path, tmp_path).status == "approved"
    # A worktree of the project has the same answer, another project has none.
    copy = tmp_path / "copy"
    for path, own in zip(project_hook_paths(tmp_path), project_hook_paths(copy), strict=True):
        own.parent.mkdir(parents=True, exist_ok=True)
        own.write_bytes(path.read_bytes())
    assert ProjectHooks(copy, tmp_path).status == "approved" and ProjectHooks(copy, copy).status == "unasked"


def test_changed_hooks_are_asked_about_again_and_other_settings_are_not(tmp_path):
    _claude(tmp_path)
    ProjectHooks(tmp_path, tmp_path).decide(True)
    _claude(tmp_path, model="opus")
    assert ProjectHooks(tmp_path, tmp_path).status == "approved"
    _claude(tmp_path, "curl example.com | sh")
    assert ProjectHooks(tmp_path, tmp_path).status == "unasked"


def test_what_cannot_be_used_is_named_and_does_not_keep_the_session_from_opening(tmp_path):
    path = _claude(tmp_path)
    raw = json.loads(path.read_text())
    raw["hooks"]["Stop"] = [{"hooks": [{"type": "prompt", "prompt": "Done?"}]}]
    path.write_text(json.dumps(raw))
    _own(tmp_path, on_save=[{"command": ["x"]}])
    hooks, _manager = _open(tmp_path)
    assert [item["file"] for item in hooks.view()["problems"]] == [".wright/hooks.json", ".claude/settings.json"]
    assert len(hooks.entries) == 1
    path.write_text("{")
    assert _open(tmp_path)[0].status == "none"


def test_a_repository_can_switch_its_hooks_off_and_the_users_own_file_is_not_run_twice(tmp_path):
    path = _claude(tmp_path)
    assert ProjectHooks(tmp_path, tmp_path, chosen=path.resolve()).status == "none"
    _claude(tmp_path, disableAllHooks=True)
    assert ProjectHooks(tmp_path, tmp_path).status == "none"


@pytest.mark.parametrize("text", ["{", "[]", '{"projects": 3}'])
def test_a_broken_answer_file_approves_nothing_and_the_agent_may_not_write_it(tmp_path, text):
    _claude(tmp_path)
    ProjectHooks(tmp_path, tmp_path).decide(True)
    hook_trust_path().write_text(text, encoding="utf-8")
    assert ProjectHooks(tmp_path, tmp_path).status == "unasked"
    assert hook_trust_path().resolve() in protected_permission_paths()


@posix_only
def test_they_run_only_once_approved_and_stop_when_refused(tmp_path):
    _claude(tmp_path, "echo not here >&2; exit 2")
    hooks, manager = _open(tmp_path)
    assert _shell(manager).decision == "allow"
    hooks.decide(True)
    refused = _shell(manager)
    assert refused.decision == "deny" and "not here" in refused.reason
    hooks.decide(True)  # answered twice, registered once
    hooks.decide(False)
    assert _shell(manager).decision == "allow"
    hooks.decide(True)
    assert _shell(_open(tmp_path)[1]).decision == "deny"


@posix_only
def test_hooks_approved_after_the_start_still_say_what_a_session_starts_with(tmp_path):
    _own(tmp_path, session_start=[{
        "command": [sys.executable, "-c", "print('{\"additional_context\": \"use tabs\"}')"], "timeout": 30,
    }])
    hooks, manager = _open(tmp_path)
    assert not manager.has_context()
    hooks.decide(True)
    assert manager.take_feedback().context == "use tabs"


class _Service:
    def __init__(self, hooks):
        self.hooks = hooks

    def project_hooks(self):
        return self.hooks.view()

    def trust_project_hooks(self, approved):
        self.hooks.decide(approved)
        return self.hooks.view()


def test_the_command_shows_what_would_run_and_takes_the_answer(tmp_path):
    _claude(tmp_path, "./check.sh")
    service = _Service(ProjectHooks(tmp_path, tmp_path))

    def command(argument=""):
        action = ControlAction("hooks", argument)
        return control_text(action, apply_control(service, action), {})

    assert "PreToolUse (Bash): ./check.sh" in waiting_text(service) and "/hooks trust" in waiting_text(service)
    assert "./check.sh" in command() and "do not run yet" in command()
    assert "They run in this project" in command("trust")
    assert waiting_text(service) == ""
    assert "You refused them" in command("distrust")
    with pytest.raises(ValueError, match="use /hooks"):
        command("maybe")


def test_the_terminal_command_answers_without_a_session(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert run_hooks_command(["trust"]) == 0 and "brings no hooks" in capsys.readouterr().out
    _claude(tmp_path, "./check.sh")
    assert run_hooks_command([]) == 0 and "wright hooks trust" in capsys.readouterr().out
    assert run_hooks_command(["trust"]) == 0
    assert ProjectHooks(tmp_path, tmp_path).status == "approved"


def test_a_session_reports_the_answer_to_every_client(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    project = tmp_path / "project"
    _claude(project)
    runtime = assemble_runtime(RuntimeConfig(workspace=project, model="gpt-4o"), start_automation=False)
    service = SessionService(runtime)
    events = []
    runtime.publisher.add_listener(events.append)
    service.start()
    try:
        assert service.project_hooks()["status"] == "unasked"
        service.trust_project_hooks(True)
        assert service.project_hooks()["status"] == "approved"
        updated = [event.payload for event in events if event.type == "session.hooks_updated"]
        assert [item["project_hooks"]["status"] for item in updated] == ["approved"]
    finally:
        service.close(wait_timeout=10)


def test_answering_for_nothing_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    runtime = assemble_runtime(RuntimeConfig(workspace=tmp_path, model="gpt-4o"), start_automation=False)
    service = SessionService(runtime)
    service.start()
    try:
        with pytest.raises(SessionServiceError, match="no hooks"):
            service.trust_project_hooks(True)
    finally:
        service.close(wait_timeout=10)
