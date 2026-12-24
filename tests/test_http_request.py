"""What http_request tells the model about a response, and what happens without a connection."""

from __future__ import annotations

import httpx
import pytest

from wright.domain.gateway.execution import ExecutionPath
from wright.domain.policy.permission.types import (
    InvocationGrant,
    InvocationIdentity,
    NetworkTarget,
)
from wright.infrastructure.runtime import network as network_module
from wright.infrastructure.runtime.network import AuthorizedNetwork
from wright.infrastructure.tools.web_tools import MAX_RESPONSE_CHARS, http_request

URL = "https://example.com/api"


def ask(*answers, method="GET", **arguments):
    """One call, answered in turn by ``answers``; returns its result and what was sent."""
    sent, left = [], list(answers)

    def transport(method, url, **options):
        sent.append(options)
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    operation = "network_read" if method == "GET" else "network_write"
    grant = InvocationGrant(
        InvocationIdentity("s"), "local", ExecutionPath("local", "/"), frozenset({operation}),
        network_targets=(NetworkTarget(URL, method, operation),),
    )
    return http_request(URL, method, network=AuthorizedNetwork(grant, transport=transport), **arguments), sent


def test_a_response_says_its_status_and_a_refused_request_says_why():
    result, _ = ask(httpx.Response(201, json={"id": 3}, headers={"Link": "<x>; rel=next", "Server": "s"}))
    assert result.ok and result.data == {"status": 201, "link": "<x>; rel=next", "response": {"id": 3}}
    result, _ = ask(httpx.Response(422, json={"error": "name is missing"}))
    assert not result.ok and result.err == "HTTP 422 Unprocessable Entity"
    assert result.data["response"] == {"error": "name is missing"}
    result, _ = ask(httpx.Response(302, headers={"Location": "/new"}))
    assert result.ok and result.data["location"] == "/new"


def test_a_large_response_is_cut_whatever_its_type():
    for answer in (httpx.Response(200, json=["x" * 100] * 1000), httpx.Response(200, text="x" * 90_000)):
        data = ask(answer)[0].data
        assert data["truncated"] and data["chars"] > 80_000 and len(data["response"]) == MAX_RESPONSE_CHARS


def test_a_response_that_is_no_text_is_named_instead_of_shown():
    data = ask(httpx.Response(200, content=b"\x89PNG\0", headers={"Content-Type": "image/png"}))[0].data
    assert data["response"] == "" and data["bytes"] == 5 and data["content_type"] == "image/png"


def test_a_list_is_sent_as_json_and_text_as_it_is():
    assert ask(httpx.Response(200), method="POST", body=[1])[1][0]["json"] == [1]
    assert ask(httpx.Response(200), method="POST", body="a=1")[1][0]["content"] == "a=1"


def test_only_a_failed_connection_is_tried_once_more(monkeypatch):
    monkeypatch.setattr(network_module, "_RETRY_SECONDS", 0)
    result, sent = ask(httpx.ConnectError("EOF"), httpx.Response(200, text="ok"), method="POST", body="x")
    assert result.ok and len(sent) == 2
    with pytest.raises(httpx.ConnectError):
        ask(httpx.ConnectError("EOF"), httpx.ConnectError("EOF"))
    # The request may have arrived: sending it again could do the thing twice.
    with pytest.raises(httpx.ReadTimeout):
        ask(httpx.ReadTimeout("late"), httpx.Response(200), method="POST")
