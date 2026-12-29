"""web_search through the ChatGPT sign-in."""

from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest

from wright.application.composition import web_search as chosen
from wright.infrastructure.tools.hosted_search import (
    ENDPOINT,
    HostedSearch,
    SearchUse,
    build_hosted_search_tool,
)

PAGE = {"title": "Python", "url": "https://python.org/", "snippet": "3.15.3"}


def _stream(rows, sources=("https://python.org/",), end="response.completed"):
    events = [
        {"type": "response.output_item.done", "item": {"type": "web_search_call", "action": {
            "type": "search", "sources": [{"url": url} for url in sources]}}},
        {"type": "response.output_item.done", "item": {"type": "message", "content": [
            {"type": "output_text", "text": json.dumps({"results": rows})}]}},
        {"type": end, "response": {"usage": {"input_tokens": 90, "output_tokens": 9}, "error": {"message": "too busy"}}},
    ]
    return "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)


@pytest.fixture
def search():
    used, sent = [], []

    @contextmanager
    def account(session_id):
        use = SearchUse()
        yield use
        used.append((use.input_tokens, use.output_tokens))

    def run(text, status=200, **args):
        def request(method, url, **options):
            sent.append({"method": method, "url": url, **options})
            return httpx.Response(status, text=text)

        tool = build_hosted_search_tool(HostedSearch("small", lambda: "token", account))
        return tool.call({"query": "python", **args}, SimpleNamespace(network=SimpleNamespace(request=request), capabilities=None))

    return SimpleNamespace(run=run, used=used, sent=sent)


def test_it_returns_only_pages_the_search_gave(search):
    result = search.run(_stream([PAGE, {**PAGE, "url": "https://made.up/"}]), max_results=3)
    assert result.ok and result.data == {"results": [PAGE]} and search.used == [(90, 9)]
    [sent] = search.sent
    assert (sent["method"], sent["url"], sent["operation"]) == ("POST", ENDPOINT, "network_read")
    assert sent["json"]["tools"][0]["type"] == "web_search" and sent["json"]["store"] is False
    # The same question again costs nothing.
    assert search.run("", max_results=3).data == {"results": [PAGE]} and len(search.sent) == 1


def test_an_answer_without_a_page_is_given_as_such(search):
    result = search.run(_stream([{"title": "Weather", "url": "", "snippet": "2–12°C"}], sources=()))
    assert result.data == {"results": [], "facts": ["2–12°C"]}


def test_what_goes_wrong_is_said(search):
    refused = search.run("secret detail", status=429)
    assert not refused.ok and "429" in refused.err and "secret" not in refused.err
    with pytest.raises(RuntimeError, match="too busy"):
        search.run(_stream([PAGE], end="response.failed"))
    with pytest.raises(RuntimeError, match="without an answer"):
        search.run("")


def test_a_key_comes_first_and_off_is_off(monkeypatch):
    service = SimpleNamespace(sharing_enabled=lambda: True, access_token=lambda: "token")
    monkeypatch.setattr(chosen, "chatgpt_service", lambda: service)
    for name in ("TAVILY_API_KEY", "BRAVE_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    def target(setting):
        return [tool.access_descriptor({"query": "x"}).targets[0].value for tool in chosen.web_search_tools(setting)]

    assert target("auto") == target("openai") == [ENDPOINT]
    assert target("off") == target("tavily") == []
    monkeypatch.setenv("TAVILY_API_KEY", "test")
    assert target("openai") == [ENDPOINT] and "tavily" in target("auto")[0]
    monkeypatch.delenv("TAVILY_API_KEY")
    service.sharing_enabled = lambda: False
    assert target("auto") == target("openai") == []
