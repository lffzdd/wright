"""Spoken input: what each provider is sent, what comes back, and what the page is told when it cannot work."""

import base64
import io
import json
import subprocess
import wave

import httpx
import pytest

from wright.application.composition.voice import chosen_speech_model, spoken_text
from wright.domain.model.voice import MAX_WORDS, respell, vocabulary
from wright.infrastructure.llm.speech_api import (
    SpeechError,
    SpeechModel,
    speech_request,
    speech_text,
    write_down,
)

OPENAI = SpeechModel("openai/gpt-transcribe", "openai", "OpenAI", "gpt-transcribe", "https://api.openai.com/v1", "k")
OWN = SpeechModel("own/whisper", "own", "Own", "whisper-large-v3", "http://127.0.0.1:9000/v1", "")
SILICON = SpeechModel("sf/s", "sf", "SiliconFlow", "FunAudioLLM/SenseVoiceSmall", "https://api.siliconflow.cn/v1", "k")
QWEN = SpeechModel("q/a", "q", "Qwen", "qwen3-asr-flash", "https://dashscope.aliyuncs.com/compatible-mode/v1", "k")
GOOGLE = SpeechModel("g/g", "g", "Google", "gemini-helium", "https://generativelanguage.googleapis.com/v1beta/openai", "k")
WORDS = ("Wright", "worktree")


def recording(seconds=1.0, rate=16_000):
    target = io.BytesIO()
    with wave.open(target, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(b"\0\0" * int(seconds * rate))
    return target.getvalue()


def test_each_provider_is_asked_in_its_own_way():
    audio = b"RIFF"
    encoded = base64.b64encode(audio).decode()
    sent = speech_request(OPENAI, audio, WORDS)
    assert OPENAI.url.endswith("/v1/audio/transcriptions") and OPENAI.headers() == {"Authorization": "Bearer k"}
    assert sent["data"] == {"model": "gpt-transcribe", "keywords[]": ["Wright", "worktree"]}
    assert sent["files"]["file"] == ("recording.wav", audio, "audio/wav")

    # A server of one's own takes OpenAI's older form, and needs no key.
    assert speech_request(OWN, audio, WORDS)["data"] == {"model": OWN.model, "prompt": "Wright, worktree"} and OWN.headers() == {}
    assert speech_request(SILICON, audio, WORDS)["data"] == {"model": SILICON.model}

    sent = speech_request(QWEN, audio, WORDS)["json"]
    assert QWEN.url.endswith("/compatible-mode/v1/chat/completions")
    assert sent["messages"][0]["content"][0]["text"] == "Wright, worktree"
    assert sent["messages"][1]["content"][0]["input_audio"]["data"] == f"data:audio/wav;base64,{encoded}"

    sent = speech_request(GOOGLE, audio, WORDS)["json"]
    assert GOOGLE.url == "https://generativelanguage.googleapis.com/v1beta/interactions" and "x-goog-api-key" in GOOGLE.headers()
    assert "Wright, worktree" in sent["input"][0]["text"] and sent["input"][1]["data"] == encoded


@pytest.mark.parametrize(("model", "body", "text"), [
    (OPENAI, {"text": " hello "}, "hello"),
    (OPENAI, {"text": ""}, ""),
    (SILICON, {"text": "好的。😊"}, "好的。"),
    (QWEN, {"choices": [{"message": {"content": "你好"}}]}, "你好"),
    (GOOGLE, {"status": "completed", "steps": [
        {"type": "thought", "content": [{"type": "text", "text": "hm"}]},
        {"type": "model_output", "content": [{"type": "text", "text": "hi"}]},
    ]}, "hi"),
    (GOOGLE, {"status": "completed", "steps": []}, ""),
])
def test_the_words_are_found_in_every_kind_of_reply(model, body, text):
    assert speech_text(model, httpx.Response(200, json=body)) == text


@pytest.mark.parametrize("answer", [
    httpx.Response(401, json={"error": {"message": "bad key"}}), httpx.Response(200, json={"message": "bad key"}),
])
def test_the_reason_of_a_refusal_is_passed_on(answer):
    with pytest.raises(SpeechError, match="bad key") as failed:
        speech_text(OPENAI, answer)
    assert failed.value.display_code == "error.voice_refused"


def test_what_is_no_recording_or_too_long_is_not_sent(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *_a, **_k: pytest.fail("must not be sent"))
    for audio, code in ((b"webm", "error.voice_unreadable"), (recording(302, 100), "error.voice_too_long"),
                        (b"x" * (10 * 1024 * 1024 + 1), "error.voice_too_long")):
        with pytest.raises(SpeechError) as failed:
            write_down(OPENAI, audio)
        assert failed.value.display_code == code


def test_no_connection_is_said_so(monkeypatch):
    def offline(*_args, **_options):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(httpx, "post", offline)
    with pytest.raises(SpeechError) as failed:
        write_down(OPENAI, recording())
    assert (failed.value.display_code, failed.value.display_params) == ("error.voice_unreachable", {"provider": "OpenAI"})


def test_the_project_and_its_branch_come_first_among_the_hints():
    words = vocabulary("wright", "feat/voice-input", [f"src/part{n}Name.py" for n in range(99)])
    assert words[:4] == ("wright", "feat", "voice", "input") and "worktree" in words and len(words) == MAX_WORDS
    assert vocabulary("", "HEAD")[0] == "MCP"


@pytest.mark.parametrize(("heard", "written"), [
    ("把 work tree 里的 use reducer 删掉", "把 worktree 里的 useReducer 删掉"),
    ("检查type script的json解析", "检查TypeScript的JSON解析"),
    ("Local host, please. I like git. Hub", "localhost, please. I like git. Hub"),
    ("Agent 和 agents 不变", "Agent 和 agents 不变"),
])
def test_names_are_written_as_in_the_code(heard, written):
    assert respell(heard, vocabulary("shop", "main", ["src/useReducer.ts", "agent.py"])) == written


def test_the_model_comes_from_the_settings(monkeypatch):
    with pytest.raises(SpeechError) as failed:
        chosen_speech_model(None)
    assert failed.value.display_code == "error.voice_model_missing"
    monkeypatch.setenv("WRIGHT_VOICE_MODEL", "openai/audio/x-asr")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(SpeechError) as failed:
        chosen_speech_model(None)
    assert failed.value.display_code == "error.voice_model_unready"
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert (chosen_speech_model(None).model, chosen_speech_model(None).provider_name) == ("audio/x-asr", "OpenAI")


def test_changed_files_help_with_the_names_in_them(tmp_path, monkeypatch):
    project = tmp_path / "shop"
    project.mkdir()

    def git(*args):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b", *args], cwd=project, check=True, capture_output=True)

    git("init", "-b", "feat/checkout")
    (project / "useCart.ts").write_text("a")
    git("add", ".")
    git("commit", "-m", "a")
    (project / "useCart.ts").write_text("b")
    monkeypatch.setenv("WRIGHT_VOICE_MODEL", "openai/gpt-transcribe")
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    sent = []

    def answer(url, **options):
        sent.append(options)
        return httpx.Response(200, content=json.dumps({"text": "Open use cart"}))

    monkeypatch.setattr(httpx, "post", answer)
    assert spoken_text(project, recording()) == "Open useCart"
    assert {"shop", "feat", "checkout", "useCart"} <= set(sent[0]["data"]["keywords[]"])


def test_the_page_sends_a_recording_and_hears_what_is_missing(tmp_path, monkeypatch):
    from tests.test_web_server import FakeManager, _authenticated_client

    manager = FakeManager()
    manager.project_root = tmp_path
    manager.read_root = lambda session_id, registered_id=None: (tmp_path, type("Directory", (), {"project_root": tmp_path})())
    client, _ = _authenticated_client(tmp_path / "web", manager)
    page = {"headers": {"origin": "http://testserver"}, "files": {"file": ("recording.wav", recording(), "audio/wav")}}
    refused = client.get("/api/v1/voice")
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "error.voice_model_missing"
    monkeypatch.setenv("WRIGHT_VOICE_MODEL", "openai/gpt-transcribe")
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert client.get("/api/v1/voice").json() == {"provider": "OpenAI", "model": "gpt-transcribe"}
    monkeypatch.setattr(httpx, "post", lambda *_a, **_k: httpx.Response(200, json={"text": "type script"}))
    assert client.post("/api/v1/voice", data={"session_id": "session"}, **page).json() == {"text": "TypeScript"}
    page["files"] = {"file": ("recording.webm", b"webm", "audio/webm")}
    assert client.post("/api/v1/voice", **page).json()["detail"]["code"] == "error.voice_unreadable"
    client.cookies.clear()
    assert client.post("/api/v1/voice", **page).status_code == 401
