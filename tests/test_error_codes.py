"""Common failures keep a stable code from where they happen to where they are shown."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

from tests.test_oneshot import once  # noqa: F401 - fixture
from wright.application.session.directory import SessionDirectory, SessionDirectoryError
from wright.application.session_runtime.events import UiEventEnvelope
from wright.application.workspace.timeline import project_timeline
from wright.common.errors import coded, error_display
from wright.domain.gateway.credentials import CredentialError
from wright.domain.model.command.record import CommandOutcome
from wright.domain.model.llm.catalog import ModelRouteError
from wright.domain.model.llm.model_errors import (
    ModelReplyError,
    ReplyEnded,
    ReplyInterrupted,
    describe_model_error,
    model_error_display,
)
from wright.domain.model.session import Session
from wright.infrastructure.persistence.session.repository import FileSessionRepository
from wright.infrastructure.tools.command.command import _project
from wright.interfaces.cli.input import CliInputController
from wright.interfaces.i18n import catalog, error_text, set_locale
from wright.interfaces.rendering.subscriber import RendererEventSubscriber
from wright.interfaces.rendering.tool import call_failure
from wright.interfaces.web.auth import BootstrapAuth
from wright.interfaces.web.runtime_manager import RuntimeManager
from wright.interfaces.web.server import create_app

ROOT = Path(__file__).resolve().parents[1]
REQUEST = httpx.Request("POST", "https://api.example.test/v1/chat/completions")


def _status(status, message="no", **body):
    return openai.APIStatusError(
        message, response=httpx.Response(status, request=REQUEST), body={"error": {"message": message, **body}},
    )


def _unreachable():
    error = openai.APIConnectionError(request=REQUEST)
    error.__cause__ = httpx.ConnectError("[Errno 61] Connection refused")
    return error


# --- naming the failure


@pytest.mark.parametrize(("error", "code"), [
    (_status(401), "error.key_refused"),
    (_status(400, code="invalid_api_key"), "error.key_refused"),
    (_status(429, "slow down"), "error.rate_limited"),
    (_status(429, code="insufficient_quota"), "error.usage_limit"),
    (_status(402, "Insufficient Balance"), "error.usage_limit"),
    (_status(400, "Your credit balance is too low"), "error.usage_limit"),
    (_status(429, code="subscription_sharing_usage_limit_exceeded"), "error.chatgpt_limit"),
    (RuntimeError("subscription_sharing_usage_unavailable"), "error.chatgpt_limit"),
    (_status(404, "The model `x` does not exist", code="model_not_found"), "error.model_unknown"),
    (_status(404, "model: claude-nope"), "error.model_unknown"),
    (_unreachable(), "error.model_unreachable"),
    (openai.APITimeoutError(request=REQUEST), "error.model_unreachable"),
    (httpx.ReadError("connection reset"), "error.model_unreachable"),
    # Named, and the provider's own words come along as the detail.
    (_status(400, "context length exceeded"), "error.context_full"),
    (_status(400, "prompt is too long: 210000 tokens > 200000 maximum"), "error.context_full"),
    (_status(400, "This model's maximum context length is 8192 tokens", code="context_length_exceeded"), "error.context_full"),
    (_status(400, "blocked", code="content_filter"), "error.model_refused"),
    (_status(400, "Invalid prompt: your prompt was flagged as potentially violating our usage policy.", code="invalid_prompt"),
     "error.model_refused"),
    (_status(400, "Invalid prompt: messages must not be empty", code="invalid_prompt"), "error.request_refused"),
    (_status(400, "temperature must be at most 2"), "error.request_refused"),
    (_status(400, "messages: text content blocks must be non-empty"), "error.request_refused"),
    (_status(403, "country not supported"), "error.model_denied"),
    (_status(404, "no such route"), "error.request_refused"),
    (_status(500, "boom"), "error.model_server"),
    (_status(200, "Overloaded", type="overloaded_error"), "error.model_server"),
    (ModelReplyError("x", {"code": "rate_limit_exceeded", "message": "slow"}), "error.rate_limited"),
    (ModelReplyError("x", {"code": "context_length_exceeded", "message": "long"}), "error.context_full"),
    (ReplyEnded("nothing"), "error.reply_unreadable"),
    (ReplyInterrupted("cut"), "error.reply_cut"),
    (ValueError("odd"), ""),
])
def test_model_failures_get_a_code_only_when_it_is_certain(error, code):
    assert model_error_display(error, "local/m")[0] == code


def test_a_failure_is_named_through_the_errors_it_was_raised_from():
    try:
        try:
            raise coded(CredentialError("Set X"), "error.key_missing", model="m")
        except CredentialError as exc:
            raise ModelRouteError("wrapped") from exc
    except ModelRouteError as exc:
        assert error_display(exc) == ("error.key_missing", {"model": "m"})
        assert model_error_display(exc, "other") == ("error.key_missing", {"model": "m"})
    assert error_display(ValueError("odd")) == ("", {})


@pytest.mark.parametrize("message", [
    "Incorrect API key provided: SECRET-key-1. See the docs",
    "Authentication Fails, Your api key: SECRET-key-1 is invalid",
    "bad header Authorization: Bearer SECRET-key-1",
    "{'x-api-key': 'SECRET-key-1'}",
    "Invalid token: SECRET-key-1",
    "Incorrect API key provided: sk-SECRET-key-1",
    "sk-abcd****SECRET",
])
def test_a_refused_key_is_never_shown(message):
    for error in (_status(401, message), _status(429, message), _status(400, message), RuntimeError(message)):
        code, params = model_error_display(error, "local/m")
        shown = describe_model_error(error) + str(params) + (catalog.EN.get(code) or "")
        assert "SECRET" not in shown


# --- every interface knows the same codes


def test_an_answer_about_the_key_hides_any_word_that_may_be_it():
    text = describe_model_error(_status(401, "Key abcSECRET123 is disabled for this project"))
    assert text == "Model request failed (HTTP 401): Key [redacted] is disabled for this project"


def _web_catalogs():
    text = (ROOT / "web/src/i18n.ts").read_text(encoding="utf-8")
    english, chinese = text.split("const ZH", 1)
    pattern = r'^\s*"(error\.\w+)": "(.*)",$'
    return [dict(re.findall(pattern, part, re.MULTILINE)) for part in (english, chinese)]


def test_the_terminals_and_the_web_console_explain_every_code():
    used = set()
    for path in (ROOT / "src/wright").rglob("*.py"):
        if "interfaces" not in path.parts:
            used |= set(re.findall(r'"(error\.\w+)"', path.read_text(encoding="utf-8")))
    assert len(used) > 10
    for table in (catalog.EN, catalog.ZH, *_web_catalogs()):
        assert used - set(table) == set()
        for code in used:
            assert set(re.findall(r"{(\w+)}", table[code])) - {"env_file"} <= set(re.findall(r"{(\w+)}", catalog.EN[code]))


def test_an_unknown_error_keeps_its_own_words():
    set_locale("zh-CN")
    assert error_text(ValueError("odd thing")) == "odd thing"
    assert error_text(coded(ValueError("from a newer version"), "error.not_yet_known")) == "from a newer version"


# --- opening a session


def _directory(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    return SessionDirectory(project)


def test_opening_failures_say_the_next_step_in_the_interface_language(tmp_path, monkeypatch):
    set_locale("zh-CN")
    directory = _directory(tmp_path, monkeypatch)
    for arguments, expected in (
        ({"resume": "nope"}, ("nope", "--resume")),
        ({"resume": "../etc"}, ("../etc", "--resume")),
        ({"continue_latest": True}, ("还没有保存过会话",)),
    ):
        with pytest.raises(SessionDirectoryError) as caught:
            directory.open(**arguments)
        assert all(text in error_text(caught.value) for text in expected)
    with pytest.raises(SessionDirectoryError) as caught:
        SessionDirectory(tmp_path / "gone")
    assert "工作目录不存在" in error_text(caught.value)


def test_resuming_an_unknown_session_in_the_console_is_a_message_and_not_the_end(tmp_path, monkeypatch):
    notices: list[str] = []
    controller = CliInputController(
        service=SimpleNamespace(), agent_idle=None, directory=_directory(tmp_path, monkeypatch),
        renderer=SimpleNamespace(on_system_notice=notices.append, on_turn_begin=lambda: None, on_turn_ended=lambda _outcome: None),
    )
    assert controller._dispatch_control("/resume nope") is True
    assert "no saved session nope" in notices[-1]


# --- a turn that fails


def _failed_event(**payload):
    return UiEventEnvelope(2, "s", "e", 1, "now", "p", "session", "turn.failed", payload)


def test_a_failed_turn_is_explained_in_the_terminal():
    set_locale("zh-CN")
    notices: list[str] = []
    show = RendererEventSubscriber(SimpleNamespace(
        on_system_notice=lambda text, **_: notices.append(text), on_turn_begin=lambda: None, on_turn_ended=str,
    ))
    show(_failed_event(error="HTTP 401", code="error.key_refused", params={"model": "openai/m"}))
    show(_failed_event(error="odd {thing}"))
    assert notices[0].startswith("本轮失败：厂商拒绝了 openai/m 的 Key") and "/connect" in notices[0] and "wright --chatgpt-login" in notices[0]
    assert notices[1] == "本轮失败：odd {thing}"


def test_a_failed_run_keeps_its_code_when_the_session_is_saved(tmp_path):
    session = Session.create("system", tmp_path)
    session.begin_user_turn("hello")
    session.append_user_message("hello")
    session.mark_failed("HTTP 401", "error.key_refused", {"model": "m"})
    session.mark_failed("later", "error.rate_limited", {})  # the first reason stays
    store = FileSessionRepository(tmp_path / "sessions")
    store.save(session)
    saved = store.load(session.session_id)
    status = [item for item in project_timeline(saved, []) if item["kind"] == "status"]
    assert [(item["text"], item["code"], item["params"]) for item in status] == [
        ("HTTP 401", "error.key_refused", {"model": "m"}),
    ]


def test_a_one_shot_run_names_the_failure(once):  # noqa: F811
    import json

    code, out, _err, _model = once("-p", "hi", "--output", "json", replies=[_status(401, "bad sk-SECRET")])
    result = json.loads(out)
    assert code == 1 and result["error_code"] == "error.key_refused"
    assert "local/m" in result["error"] and "SECRET" not in out

    code, out, _err, _model = once("-p", "hi", "--output", "json", replies=[ValueError("odd")])
    result = json.loads(out)
    assert result["error_code"] == "" and "odd" in result["error"]

    set_locale("zh-CN")
    code, _out, err, _model = once("-p", "hi", "--resume", "nope", replies=[])
    assert code == 1 and "没有已保存的会话 nope" in err


# --- the web console


def test_the_web_console_receives_the_code_with_the_original_text(tmp_path, monkeypatch):
    directory = _directory(tmp_path, monkeypatch)
    manager = RuntimeManager(directory.project_root, base_args=argparse.Namespace(), directory=directory)
    client = TestClient(create_app(manager, BootstrapAuth("secret"), static_dir=tmp_path))
    headers = {"origin": "http://testserver"}
    client.post("/api/v1/auth/exchange", json={"token": "secret"}, headers=headers)
    answer = client.post("/api/v1/sessions", json={"resume": "nope"}, headers=headers)
    assert answer.status_code == 409
    assert answer.json()["detail"] == {
        "message": "checkpoint not found: nope", "code": "error.session_not_found", "params": {"session_id": "nope"},
    }
    assert client.get("/api/v1/sessions/nope/preview").json()["detail"]["code"] == "error.session_not_found"


def test_a_first_message_without_a_model_says_to_choose_one(tmp_path, monkeypatch):
    for name in ("OPENAI_MODEL", "WRIGHT_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("wright.application.composition.runtime.load_env", lambda: None)
    set_locale("zh-CN")
    with pytest.raises(SessionDirectoryError) as caught:
        _directory(tmp_path, monkeypatch).open()
    assert error_display(caught.value) == ("error.no_model", {})
    assert "还没有选择模型" in error_text(caught.value)


def test_a_stopped_command_says_so_in_the_language_of_the_interface():
    data = {"output": "started\n", "returncode": -15}
    result = _project(CommandOutcome(False, "The command was cancelled before it ended.", data, cancelled=True))
    assert "cancelled before it ended" in result.err  # what the model reads
    set_locale("zh-CN")
    assert call_failure(result.to_dict(), result.err) == "没有运行完就停止了。"
    assert _project(CommandOutcome(False, "Command exited with code 1", data)).display is None
