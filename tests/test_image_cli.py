"""Exercise the two official protocols offline, including nested failures and lost final messages."""

from __future__ import annotations

import base64
import hashlib
import sys
from uuid import uuid4

import pytest

from tests.test_attachments import _png_bytes
from wright.domain.model.tool_runtime import ToolCancelledError, ToolRuntime
from wright.infrastructure.llm import image_cli as cli
from wright.infrastructure.llm.image_api import ImageError

PNG = _png_bytes()


class Stream:
    def __init__(self, *events):
        self.runtime = ToolRuntime()
        self.rows = iter(events)
        self.sent = []

    def send(self, *args):
        self.sent.append(args)

    def events(self):
        return self.rows


def codex_stream(path, data=PNG):
    item = {"type": "imageGeneration", "status": "completed", "result": base64.b64encode(data).decode(),
            "inputImages": [{"sha256": hashlib.sha256(PNG).hexdigest()}], "savedPath": str(path / "does-not-exist")}
    return Stream(
        {"id": 1, "result": {}}, {"id": 5, "result": {"account": {"type": "chatgpt"}}},
        {"id": 2, "result": {"thread": {"id": "t"}, "modelProvider": "openai", "sandbox": {"type": "readOnly"}}},
        {"id": 3, "result": {"turn": {"id": "turn"}}},
        {"method": "item/completed", "params": {"threadId": "t", "turnId": "wrong", "item": item}},
        {"method": "item/completed", "params": {"threadId": "t", "turnId": "turn", "item": item}},
        {"method": "thread/tokenUsage/updated", "params": {"threadId": "t", "tokenUsage": {"total": {"inputTokens": 31}}}},
    )


def test_codex_checks_references_and_recovers_bytes_without_path(tmp_path):
    path = tmp_path / "ref.png"
    path.write_bytes(PNG)
    stream = codex_stream(tmp_path)
    reply = cli._codex(stream, tmp_path, "edit", [path])
    assert (reply.data, reply.input_tokens) == (PNG, 31)
    assert stream.sent[3][1]["ephemeral"] and stream.sent[3][1]["sandbox"] == "read-only"
    path.write_bytes(b"changed")
    with pytest.raises(ImageError, match="reference"):
        cli._codex(codex_stream(tmp_path), tmp_path, "edit", [path])


def agy_stream(session, error=None):
    return Stream(
        {"event": "init", "conversation_id": session, "init": {"agent": "illustrator"}},
        {"event": "step_update", "step_update": {"step_type": "tool", "tool_name": "generate_image",
         "state": "DONE", "step_index": 2, "conversation_id": session, "tool_info": {"error": error}}},
        {"event": "result", "result": {"status": "SUCCESS", "conversation_id": session,
         "response": "/unrelated/image.png", "usage": {"output_tokens": 42}}},
    )


def test_agy_ignores_free_text_and_detects_nested_errors(tmp_path):
    session = str(uuid4())
    folder = tmp_path / session
    folder.mkdir()
    (folder / "picture.png").write_bytes(PNG)
    reply = cli._agy(agy_stream(session), tmp_path)
    assert (reply.data, reply.output_tokens) == (PNG, 42)
    with pytest.raises(ImageError, match="503"):
        cli._agy(agy_stream(session, {"message": "HTTP 503"}), tmp_path)
    (folder / "other.jpg").write_bytes(PNG)
    with pytest.raises(ImageError, match="exactly one"):
        cli._agy(agy_stream(session), tmp_path)


def test_cli_does_not_pass_keys_or_use_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setenv("GOOGLE_API_KEY", "secret")
    assert not {"OPENAI_API_KEY", "GOOGLE_API_KEY"} & cli._environment().keys()
    cmd = cli._agy_command("agy", tmp_path, "/run", [])
    assert "--sandbox" in cmd and "--no-server" in cmd and "--disable-slash-commands" in cmd
    assert "tools: [generate_image]" in (tmp_path / ".agents/agents/illustrator/AGENT.md").read_text()


def test_cancellation_stops_a_silent_cli(tmp_path):
    stream = cli._Stream([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path,
                         ToolRuntime(cancellation_check=lambda: True), cli._environment())
    try:
        with pytest.raises(ToolCancelledError):
            next(stream.events())
    finally:
        stream.close()
    assert stream.proc.poll() is not None


def test_project_cannot_supply_the_runtime_or_its_launcher(tmp_path, monkeypatch):
    project = tmp_path / "project"
    scripts = project / "bin"
    scripts.mkdir(parents=True)
    monkeypatch.setenv("PATH", cli.os.pathsep.join([".", str(scripts), str(tmp_path / "trusted")]))
    assert cli._environment((project,))["PATH"] == str(tmp_path / "trusted")


def test_no_cli_execution_without_matching_approval():
    with pytest.raises(ImageError, match="authorization"):
        cli.generate_cli(cli.CliImageModel("cli/codex"), "cat", [], "", False, ToolRuntime())


def test_codex_refuses_api_key_before_starting_thread(tmp_path):
    stream = Stream({"id": 1, "result": {}}, {"id": 5, "result": {"account": {"type": "apiKey"}}})
    with pytest.raises(ImageError, match="ChatGPT"):
        cli._codex(stream, tmp_path, "draw", [])
    assert stream.sent[-1][0] == "account/read"
