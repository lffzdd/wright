"""Pictures in a conversation whose model takes text only."""

import json

import pytest

from tests.fake_model_server import PROTOCOLS, FakeModelServer, answer, failure
from wright.domain.model.llm.catalog import ModelRoute, ModelRouter
from wright.domain.model.llm.images import NOT_SHOWN, without_images
from wright.domain.model.llm.metadata import (
    MetadataCatalog,
    MetadataSnapshot,
    ModelMetadata,
)
from wright.domain.model.llm.model_errors import takes_no_images
from wright.domain.model.llm.providers import ProviderRegistry
from wright.infrastructure.llm.llm import LLMClient

PICTURE = "data:image/png;base64,AAAA"


def conversation():
    result = {"ok": True, "data": {"type": "image"}, "artifacts": [
        {"id": "a1", "call_id": "c1", "media_type": "image/png"},
        {"id": "a2", "call_id": "c1", "media_type": "text/plain"},
    ]}
    return [
        {"role": "user", "content": "look", "parts": [
            {"type": "text", "text": "look"}, {"type": "image", "attachment_id": "x", "data_url": PICTURE},
        ]},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "read", "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": "c1", "content": json.dumps(result)},
    ]


def client(server, *, sees_images=None):
    route = ModelRoute("p/m", "m", "p", server.url, "key", server.protocol, 100_000, sees_images=sees_images)
    llm = LLMClient.for_route(route, base_wait=0.01)
    for adapter in (llm.chat_adapter, llm.responses_adapter, llm.messages_adapter):
        adapter._artifact_data_url = lambda ref: PICTURE
    return llm


def pictures(request):
    return json.dumps(request).count("AAAA")


def test_a_picture_becomes_a_line_of_text_and_the_history_keeps_it():
    messages = conversation()
    before = json.dumps(messages)

    user, _call, tool = without_images(messages)

    assert user["parts"] == [{"type": "text", "text": "look"}, {"type": "text", "text": NOT_SHOWN}]
    result = json.loads(tool["content"])
    assert [item["id"] for item in result["artifacts"]] == ["a2"]
    assert result["images"] == NOT_SHOWN
    assert json.dumps(messages) == before


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_model_known_to_take_text_only_gets_no_picture(protocol):
    with FakeModelServer(protocol, [answer("ok")]) as server:
        assert list(client(server, sees_images=False)(conversation()))[-1].content == "ok"
        (request,) = server.requests
    assert pictures(request) == 0
    assert json.dumps(request).count("takes text only") == 2


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_refused_picture_is_left_out_from_then_on(protocol):
    refusal = failure(400, "This model does not support image input.")
    with FakeModelServer(protocol, [refusal, answer("ok"), answer("again")]) as server:
        llm = client(server)
        assert list(llm(conversation()))[-1].content == "ok"
        assert list(llm(conversation()))[-1].content == "again"
        assert [pictures(request) for request in server.requests] == [2, 0, 0]


def test_another_refusal_is_reported_as_it_is():
    with FakeModelServer("chat", [failure(400, "image exceeds 5 MB maximum")]) as server:
        with pytest.raises(Exception, match="5 MB"):
            list(client(server)(conversation()))
        assert len(server.requests) == 1


@pytest.mark.parametrize(("message", "expected"), [
    ("No endpoints found that support image input", True),
    ("Invalid content type. image_url is only supported by certain models.", True),
    ("Failed to deserialize: messages[1]: unknown variant `image_url`, expected `text` at line 1", True),
    ("glm-5 is not a multimodal model", True),
    ("The model doesn't support vision", True),
    ("Image input is not enabled for this model", True),
    ("Could not process image", False),
    ("image is too large", False),
    ("This model does not support tools", False),
    ("messages: too many images", False),
])
def test_only_a_model_without_eyes_counts(message, expected):
    error = RuntimeError(message)
    error.status_code = 400
    assert takes_no_images(error) is expected


def test_only_what_is_known_of_the_provider_itself_decides():
    blind = ModelMetadata(capabilities=("tools",))
    metadata = MetadataCatalog(MetadataSnapshot(providers={"deepseek": {"other": blind}}, models={"m": blind}))
    router = ModelRouter(
        ProviderRegistry(), None, metadata=metadata, listed_capabilities={"gateway": {"M": ("vision",), "n": ()}},
    )
    assert router.sees_images("gateway", "m") is True
    assert router.sees_images("gateway", "n") is False
    assert router.sees_images("deepseek", "other") is False
    assert router.sees_images("deepseek", "deepseek-flash") is False
    assert router.sees_images("openai", "gpt-6-luna") is True
    assert router.sees_images("elsewhere", "m") is None
    assert router.sees_images("elsewhere", "deepseek-flash") is None
