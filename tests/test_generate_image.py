"""generate_image: what each kind of provider is sent, where the picture goes, and who is asked."""

from __future__ import annotations

import base64
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from tests.test_attachments import _png_bytes
from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.composition.images import account_for, chosen_image_model
from wright.application.execution.services import RuntimeServices
from wright.application.permission.service import PermissionService
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.domain.model.llm.image_models import image_qualities
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.types import PermissionResponse
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.llm import image_api
from wright.infrastructure.llm.image_api import (
    ImageError,
    ImageModel,
    image_reply,
    image_request,
    resized_request,
)
from wright.infrastructure.llm.image_cli import CliImageModel
from wright.infrastructure.llm.usage_ledger import UsageLedger
from wright.infrastructure.runtime import AuthorizedExecution
from wright.infrastructure.storage.artifacts import ArtifactStore
from wright.infrastructure.storage.attachments import AttachmentStore
from wright.infrastructure.tools.image_tool import build_image_tool

pytestmark = pytest.mark.usefixtures("asks_first")

PNG = _png_bytes()
ENCODED = base64.b64encode(PNG).decode()
OPENAI = ImageModel("openai/gpt-image-2.6-flare", "openai", "OpenAI", "gpt-image-2.6-flare", "https://api.openai.com/v1", "k", "high")
GOOGLE = ImageModel("google/gemini-3-pro-image", "google", "Google", "gemini-3-pro-image",
                    "https://generativelanguage.googleapis.com/v1beta/openai/", "k", "medium")
QWEN = ImageModel("qwen/qwen-image-2.0", "qwen", "Qwen", "qwen-image-2.0", "https://dashscope.aliyuncs.com/compatible-mode/v1", "k")
SILICON = ImageModel("siliconflow/Kwai-Kolors/Kolors", "siliconflow", "SiliconFlow", "Kwai-Kolors/Kolors",
                     "https://api.siliconflow.cn/v1", "k", "high")
OWN = ImageModel("mine/sd", "mine", "Mine", "sd", "http://localhost:7000/v1", "")


@contextmanager
def _no_account(model, session_id):
    yield {}


class Provider:
    """Answers the requests of the tool and keeps them."""

    def __init__(self, monkeypatch, *answers):
        self.sent, self._answers = [], list(answers)
        monkeypatch.setattr(httpx, "request", self._request)

    def _request(self, method, url, **options):
        self.sent.append((method, url, options))
        return self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]


class World:
    def __init__(self, root: Path, model: ImageModel | CliImageModel | None = OPENAI, *,
                 after_approval=None, mode="default", answer="allow_once"):
        self.root, self.asked = root, []
        self.session = Session.create("pictures", root)
        attachments = AttachmentStore(root.parent / "attachments", self.session.session_id)
        self.artifacts = ArtifactStore(root.parent / "artifacts")
        permissions = PermissionService(FilePermissionRepository(root), execution_factory=AuthorizedExecution)
        services = RuntimeServices(artifact_store=self.artifacts, attachment_store=attachments)
        assembly = assemble_tool_capabilities(self.session, services, None, permissions=permissions)
        permissions.set_modes(self.session, permission_mode=mode)
        self.attachments = attachments

        def choose():
            if model is None:
                raise ImageError("No image model is chosen")
            return after_approval if self.asked and after_approval else model

        def approve(request):
            self.asked.append(request.prompt)
            return PermissionResponse(answer)

        self.tool = build_image_tool(choose, _no_account)
        self._dispatch = ToolDispatchService({self.tool.name: self.tool}, assembly, session=self.session,
                                             permission_workflow=AuthorizationWorkflow(approval_handler=approve))

    def call(self, **arguments):
        return self._dispatch.execute([ToolCall("generate_image", {"prompt": "a cat", **arguments}, "c")])[0].result


@pytest.fixture
def root(tmp_path):
    (tmp_path / "project").mkdir()
    return tmp_path / "project"


def _answer(payload, status=200):
    return httpx.Response(status, json=payload)


def test_each_provider_is_asked_in_its_own_way():
    assert OPENAI.url(False) == "https://api.openai.com/v1/images/generations"
    assert image_request(OPENAI, "a cat", aspect="16:9")["json"] == {
        "model": "gpt-image-2.6-flare", "prompt": "a cat", "size": "1536x864", "quality": "high"}
    assert OPENAI.url(True).endswith("/images/edits")
    assert image_request(OPENAI, "blue", [(PNG, "image/png")])["json"]["images"] == [{"image_url": f"data:image/png;base64,{ENCODED}"}]

    assert GOOGLE.url(False) == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert GOOGLE.headers()["x-goog-api-key"] == "k"
    body = image_request(GOOGLE, "a cat", [(PNG, "image/png")], "3:2")["json"]
    assert body["input"] == [{"type": "text", "text": "a cat"}, {"type": "image", "mime_type": "image/png", "data": ENCODED}]
    assert body["response_format"] == {"type": "image", "aspect_ratio": "3:2", "image_size": "2K"}

    assert QWEN.url(True) == "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
    body = image_request(QWEN, "a cat")["json"]
    assert body["input"]["messages"] == [{"role": "user", "content": [{"text": "a cat"}]}]
    assert body["parameters"]["size"] == "1328*1328"

    assert SILICON.url(True) == "https://api.siliconflow.cn/v1/images/generations"
    assert image_request(SILICON, "a cat")["json"] == {
        "model": "Kwai-Kolors/Kolors", "prompt": "a cat", "batch_size": 1, "image_size": "1024x1024"}
    assert image_request(SILICON, "blue", [(PNG, "image/png")] * 2)["json"].keys() >= {"image", "image2"}

    # A server that copies OpenAI's format gets the older form with files, and no key when there is none.
    request = image_request(OWN, "blue", [(PNG, "image/png")])
    assert request["files"] == [("image", ("image-1.png", PNG, "image/png"))] and request["data"]["prompt"] == "blue"
    assert OWN.headers() == {}


def test_the_picture_is_found_in_every_kind_of_reply():
    assert image_reply(OPENAI, _answer({"data": [{"b64_json": ENCODED}], "usage": {"input_tokens": 9, "output_tokens": 70}})) == (
        image_api.ImageReply(PNG, "", 9, 70))
    steps = [{"type": "thought"}, {"type": "model_output", "content": [
        {"type": "text", "text": "Here"}, {"type": "image", "mime_type": "image/png", "data": ENCODED}]}]
    assert image_reply(GOOGLE, _answer({"steps": steps})).data == PNG
    choice = {"message": {"content": [{"image": "https://oss.example/x.png"}]}}
    assert image_reply(QWEN, _answer({"output": {"choices": [choice]}})).link == "https://oss.example/x.png"
    assert image_reply(SILICON, _answer({"images": [{"url": "https://s3.example/x"}]})).link == "https://s3.example/x"


@pytest.mark.parametrize("answer", [
    _answer({"error": {"message": "Your request was rejected by the safety system"}}, 400),
    _answer({"code": "x", "message": "Your request was rejected by the safety system"}, 403),
    _answer({"steps": [], "error": {"message": "Your request was rejected by the safety system"}}),
])
def test_the_reason_of_a_refusal_is_passed_on(answer):
    with pytest.raises(ImageError, match="rejected by the safety system") as failed:
        image_reply(GOOGLE, answer)
    assert failed.value.display_code == "error.image_refused"


def test_a_refused_size_is_replaced_by_the_nearest_the_model_has(root, monkeypatch):
    refusal = _answer({"message": 'Invalid image_size "768x1152". Supported image_size values: 1024x1024, 768x1024, 720x1280'}, 400)
    provider = Provider(monkeypatch, refusal, _answer({"images": [{"url": f"data:image/png;base64,{ENCODED}"}]}))
    assert World(root, SILICON).call(aspect="2:3").ok
    assert [options["json"]["image_size"] for _, _, options in provider.sent] == ["768x1152", "768x1024"]
    # A square is not wide, so nothing is made instead of something else.
    provider = Provider(monkeypatch, refusal)
    result = World(root, SILICON).call(aspect="16:9")
    assert not result.ok and "makes no 16:9 images" in result.err and len(provider.sent) == 1
    assert resized_request({"json": {"prompt": "x"}}, refusal, "", SILICON) is None


def test_a_changed_picture_keeps_its_shape(root, monkeypatch):
    provider = Provider(monkeypatch, _answer({"images": [{"url": f"data:image/png;base64,{ENCODED}"}]}))
    (root / "tall.png").write_bytes(_png_bytes(size=(720, 1280)))
    assert World(root, SILICON).call(images=["tall.png"]).ok
    assert provider.sent[0][2]["json"]["image_size"] == "720x1280"


def test_only_models_with_a_choice_offer_a_quality():
    assert image_qualities(OPENAI.base_url, OPENAI.model) and image_qualities(GOOGLE.base_url, GOOGLE.model)
    assert not image_qualities(GOOGLE.base_url, "gemini-2.5-flash-image")
    assert not image_qualities(SILICON.base_url, SILICON.model) and not image_qualities(QWEN.base_url, QWEN.model)


def test_a_picture_is_saved_shown_and_can_be_undone(root, monkeypatch):
    provider = Provider(monkeypatch, _answer({"data": [{"b64_json": ENCODED}]}))
    world = World(root)
    result = world.call(file="art/cat.jpg")
    assert result.ok and result.data["file"] == "art/cat.jpg" and (result.data["width"], result.data["height"]) == (24, 12)
    with Image.open(root / "art/cat.jpg") as image:
        assert image.format == "JPEG"
    [ref] = result.artifacts
    assert world.artifacts.path_for(ref).read_bytes() == (root / "art/cat.jpg").read_bytes()
    assert provider.sent[0][2]["headers"] == {"Authorization": "Bearer k"}
    [prompt] = world.asked
    assert prompt.reason_code == "permission.image_model"


def test_without_a_file_it_is_kept_beside_the_project(root, monkeypatch):
    Provider(monkeypatch, _answer({"data": [{"b64_json": ENCODED}]}))
    world = World(root)
    first, second = world.call(), world.call()
    kept = [Path(result.data["file"]) for result in (first, second)]
    assert kept[0] != kept[1] and all(path.read_bytes() == PNG for path in kept)
    assert list(root.iterdir()) == []


def test_files_and_pictures_of_the_conversation_are_changed(root, monkeypatch):
    provider = Provider(monkeypatch, _answer({"data": [{"b64_json": ENCODED}]}))
    (root / "a.png").write_bytes(PNG)
    world = World(root)
    assert not world.call(last_images=1).ok and provider.sent == []
    attached = _png_bytes(size=(5, 5))
    record = world.attachments.register_bytes("x.png", attached, world.session.attachments)
    world.session.attachments[record.id] = record
    world.session.append_user_message("this one", [record.id])
    assert world.call(images=["a.png"], last_images=1).ok
    sent = [item["image_url"].partition(",")[2] for item in provider.sent[0][2]["json"]["images"]]
    assert [base64.b64decode(item) for item in sent] == [PNG, attached]
    assert provider.sent[0][1].endswith("/images/edits")


@pytest.mark.parametrize("arguments,problem", [
    ({"file": "cat.svg"}, "must end in"), ({"images": ["missing.png"]}, "no image file"), ({"images": ["notes.txt"]}, "image"),
])
def test_what_cannot_work_is_said_before_anything_is_sent(root, monkeypatch, arguments, problem):
    provider = Provider(monkeypatch, _answer({}))
    (root / "notes.txt").write_text("text")
    result = World(root).call(**arguments)
    assert not result.ok and problem in result.err and provider.sent == []


def test_a_mode_that_allows_edits_does_not_ask_and_a_refusal_sends_nothing(root, monkeypatch):
    provider = Provider(monkeypatch, _answer({"data": [{"b64_json": ENCODED}]}))
    for mode in ("acceptEdits", "bypass"):
        world = World(root, mode=mode)
        assert world.call(file=f"{mode}.png").ok and world.asked == []
    # Outside the session's folders it is asked about in every mode.
    world = World(root, mode="acceptEdits", answer="deny")
    assert not world.call(file=str(root.parent / "elsewhere.png")).ok and len(world.asked) == 1
    provider.sent.clear()
    assert not World(root, answer="deny").call().ok and provider.sent == []


def test_an_answer_can_be_remembered_for_the_tool(root, monkeypatch):
    Provider(monkeypatch, _answer({"data": [{"b64_json": ENCODED}]}))
    world = World(root, answer="allow_session_rule")
    assert world.call().ok and world.call(file="b.png").ok
    assert len(world.asked) == 1


def test_without_a_model_it_says_so_without_a_question_and_is_only_found_by_search(root):
    world = World(root, None)
    result = world.call()
    assert not result.ok and "No image model" in result.err and world.asked == []
    assert not world.tool.stub_to_model and World(root).tool.stub_to_model


@pytest.mark.parametrize("link,reason", [
    ("http://pictures.example/x.png", "not HTTPS"), ("https://127.0.0.1/x.png", "private"), ("file:///etc/passwd", "not HTTPS"),
])
def test_only_a_public_link_is_followed(link, reason):
    with pytest.raises((ImageError, PermissionError), match=reason):
        image_api.download_image(link, SILICON, 1000)


def test_a_linked_picture_is_fetched_without_the_key_and_within_a_limit(monkeypatch):
    asked = []

    @contextmanager
    def stream(method, url, **options):
        asked.append(options)
        yield httpx.Response(200, content=PNG)

    monkeypatch.setattr(httpx, "stream", stream)
    monkeypatch.setattr(image_api, "ensure_public_destination", lambda host, port: None)
    assert image_api.download_image("https://s3.example/x", SILICON, 10_000) == PNG
    assert "headers" not in asked[0] and asked[0]["follow_redirects"] is False
    with pytest.raises(ImageError, match="larger than"):
        image_api.download_image("https://s3.example/x", SILICON, 10)


def test_every_request_is_in_the_ledger_and_a_budget_holds(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.sqlite3", clock=lambda: datetime(2026, 12, 5, tzinfo=timezone.utc))
    limit = 0
    account = account_for(ledger, None, lambda: limit)
    with account(OPENAI, "s") as entry:
        entry["reply"] = image_api.ImageReply(PNG, "", 10, 200)
    with pytest.raises(ImageError), account(OPENAI, "s"):
        raise ImageError("refused")
    month = json.loads(json.dumps(ledger.month()))
    [row] = month["days"]
    # The one that made nothing cost nothing; what the other cost is not known.
    assert (row["requests"], row["unknown"], row["output_tokens"]) == (2, 1, 200)
    limit = 5
    with pytest.raises(ImageError, match="budget") as failed, account(OPENAI, "s"):
        pytest.fail("must not be sent")
    assert failed.value.display_code == "error.image_budget"


def test_the_model_comes_from_the_settings_and_a_sign_in_does_not_do(monkeypatch):
    with pytest.raises(ImageError, match="No image model is chosen"):
        chosen_image_model(None)
    monkeypatch.setenv("WRIGHT_IMAGE_MODEL", "openai/gpt-image-2.6-flare")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ImageError, match="OPENAI_API_KEY") as failed:
        chosen_image_model(None)
    assert failed.value.display_code == "error.image_model_unready"
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    model = chosen_image_model(None)
    assert (model.provider, model.model, model.quality) == ("openai", "gpt-image-2.6-flare", "auto") and "x" not in repr(model).split("'")


def test_a_saved_picture_keeps_what_was_there_for_undo(tmp_path):
    from wright.infrastructure.tools.file.common import _write_bytes

    noted = []
    path = tmp_path / "a.png"
    path.write_bytes(b"old")
    execution = SimpleNamespace(read_bytes=lambda p: Path(p.value).read_bytes(), write_bytes=lambda p, d: Path(p.value).write_bytes(d))
    runtime = SimpleNamespace(execution=execution, tool_call_id="c", tool_name="generate_image",
                              file_journal=SimpleNamespace(note_bytes=lambda absolute, **rest: noted.append(rest["before"])))
    _write_bytes(SimpleNamespace(value=str(path)), PNG, runtime)
    assert path.read_bytes() == PNG and noted == [b"old"]
    assert Image.open(BytesIO(path.read_bytes())).size == (24, 12)


@pytest.mark.parametrize("ref", ["cli/codex", "cli/agy"])
def test_cli_selection_approval_and_artifacts(root, monkeypatch, ref):
    monkeypatch.setenv("WRIGHT_IMAGE_MODEL", ref)
    model = chosen_image_model(None)
    assert model == CliImageModel(ref)
    calls = []

    def generate(model, prompt, images, aspect, transparent, runtime):
        calls.append((model.ref, prompt, images, aspect, transparent))
        return image_api.ImageReply(PNG)

    monkeypatch.setattr("wright.infrastructure.tools.image_tool.generate_cli", generate)
    assert not World(root, model, answer="deny").call().ok
    assert not calls
    (root / "in.png").write_bytes(PNG)
    world = World(root, model)
    result = world.call(images=["in.png"], file="out.png", aspect="3:2")
    assert result.ok, result.err
    assert world.asked and result.artifacts and (root / "out.png").read_bytes() == PNG
    assert calls == [(ref, "a cat", [(PNG, "image/png")], "3:2", False)]
    assert not world.call(transparent_background=True, file="bad.jpg").ok
    assert len(calls) == 1


def test_subscription_usage(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.sqlite3")
    with account_for(ledger, None, lambda: 5)(CliImageModel("cli/agy"), "s") as entry:
        entry["reply"] = image_api.ImageReply(PNG, "", 123, 45)
    month = ledger.month()
    assert '"billing": "plan"' in json.dumps(month)
    assert month["days"][0]["input_tokens"] == 123


@pytest.mark.parametrize("provider", ["agy", "codex"])
def test_missing_cli_stops_after_approval(root, monkeypatch, provider):
    import shutil

    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, **kw: None if name == provider else which(name, **kw))
    world = World(root, CliImageModel("cli/" + provider))
    result = world.call()
    assert world.asked and not result.ok and "Install" in result.err, result.err


def test_cli_approval_cannot_be_reused_for_paid_api(root, monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("CLI approval must never dispatch an API request")

    monkeypatch.setattr(httpx, "request", unexpected_request)
    world = World(root, CliImageModel("cli/codex"), after_approval=OPENAI)
    result = world.call()
    assert not result.ok and "backend changed" in result.err
