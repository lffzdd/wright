"""Sign in with ChatGPT: local store, OAuth callback, routing priority."""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import httpx
import pytest

from wright.application.models import (
    ChatGPTService,
    ChatGPTSignIn,
    EnvironmentCredentials,
)
from wright.domain.gateway.chatgpt import ChatGPTAuthError
from wright.domain.model.llm.catalog import ModelRoute, ModelRouteError, ModelRouter
from wright.domain.model.llm.model_errors import describe_model_error
from wright.domain.model.llm.providers import ProviderRegistry
from wright.infrastructure.chatgpt.oauth import LocalChatGPTAuth
from wright.infrastructure.chatgpt.store import (
    ChatGPTStore,
    profile_from_token_response,
)
from wright.infrastructure.llm.llm import LLMClient


def _identity(token, *, audience, nonce):
    return {
        "sub": "user-1",
        "email": "ada@example.com",
        "iss": "https://auth.openai.com",
        "nonce": nonce,
        "aud": audience,
    }


def _token_payload(**extra):
    body = {
        "access_token": "access-1",
        "refresh_token": "refresh-1",
        "id_token": "id-1",
        "token_type": "Bearer",
        "expires_in": 3600,
        "scope": "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct",
    }
    body.update(extra)
    return body


def _auth(tmp_path, handler, **kwargs) -> LocalChatGPTAuth:
    transport = httpx.MockTransport(handler)
    return LocalChatGPTAuth(
        tmp_path,
        http=httpx.Client(transport=transport),
        verify_id_token=_identity,
        open_browser=lambda url: True,
        **kwargs,
    )


def test_status_never_includes_tokens(tmp_path):
    store = ChatGPTStore(tmp_path)
    profile = profile_from_token_response(
        _token_payload(),
        identity={"sub": "user-1", "email": "ada@example.com", "iss": "https://auth.openai.com"},
        client_id="oaiapp_1",
        host_id=store.host_id(),
        scopes=("chatgpt.tokens.use.direct", "openid"),
    )
    store.save_profile(profile)
    auth = LocalChatGPTAuth(tmp_path, verify_id_token=_identity)
    status = auth.status().as_dict()
    dumped = json.dumps(status)
    assert status["connected"] is True
    assert status["sharing"] is True
    assert status["email"] == "ada@example.com"
    assert "access-1" not in dumped
    assert "refresh-1" not in dumped
    assert "id-1" not in dumped
    assert "access_token" not in dumped


def test_finish_login_rejects_a_mismatched_state(tmp_path):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=_token_payload())

    auth = _auth(tmp_path, handler)
    auth.start_login("http://127.0.0.1:1455/auth/callback")
    with pytest.raises(ChatGPTAuthError, match="state"):
        auth.finish_login({"state": "wrong", "code": "code", "client_id": "oaiapp_1"})
    assert calls == []


def test_a_failed_sign_in_is_reported_until_the_next_one_starts(tmp_path):
    auth = _auth(tmp_path, lambda _request: httpx.Response(200, json=_token_payload()))
    url = auth.start_login("http://127.0.0.1:1455/auth/callback")
    state = dict(httpx.URL(url).params)["state"]
    with pytest.raises(ChatGPTAuthError, match="denied"):
        auth.finish_login({"state": state, "error": "access_denied"})
    assert auth.status().as_dict()["login_error"] == "ChatGPT sign-in was denied"

    auth.start_login("http://127.0.0.1:1455/auth/callback")
    assert auth.status().login_error == ""


def test_finish_login_exchanges_the_code_and_saves_a_profile(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith("/oauth/token")
        return httpx.Response(200, json=_token_payload())

    auth = _auth(tmp_path, handler)
    url = auth.start_login("http://127.0.0.1:1455/auth/callback")
    assert "agent_name_hint=Wright" in url
    assert "client_id=dynamic_agent_client" in url
    pending = auth._pending
    assert pending is not None
    status = auth.finish_login({
        "state": pending.state, "code": "code-1", "client_id": "oaiapp_1",
        "scope": pending and "chatgpt.tokens.use.direct openid",
    })
    assert status.connected and status.sharing
    assert status.email == "ada@example.com"
    assert auth.access_token() == "access-1"
    saved = (tmp_path / "chatgpt" / "profile.json").read_text(encoding="utf-8")
    assert "access-1" in saved
    if os.name != "nt":
        assert (tmp_path / "chatgpt" / "profile.json").stat().st_mode & 0o777 == 0o600


def test_refresh_replaces_access_and_refresh_tokens_together(tmp_path):
    store = ChatGPTStore(tmp_path)
    profile = profile_from_token_response(
        _token_payload(),
        identity={"sub": "user-1", "email": "ada@example.com", "iss": "https://auth.openai.com"},
        client_id="oaiapp_1",
        host_id=store.host_id(),
        scopes=("chatgpt.tokens.use.direct",),
    )
    profile = replace(profile, expires_at=0)
    store.save_profile(profile)

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.content.decode()
        assert "grant_type=refresh_token" in body
        assert "refresh-1" in body
        return httpx.Response(200, json=_token_payload(access_token="access-2", refresh_token="refresh-2"))

    auth = _auth(tmp_path, handler)
    assert auth.access_token() == "access-2"
    saved = json.loads((tmp_path / "chatgpt" / "profile.json").read_text(encoding="utf-8"))
    assert saved["access_token"] == "access-2"
    assert saved["refresh_token"] == "refresh-2"


def test_logout_removes_the_profile(tmp_path):
    store = ChatGPTStore(tmp_path)
    store.save_profile(profile_from_token_response(
        _token_payload(),
        identity={"sub": "user-1", "email": "ada@example.com", "iss": "https://auth.openai.com"},
        client_id="oaiapp_1",
        host_id=store.host_id(),
        scopes=("chatgpt.tokens.use.direct",),
    ))
    auth = LocalChatGPTAuth(tmp_path, verify_id_token=_identity)
    assert auth.sharing_enabled()
    auth.logout()
    assert auth.status().connected is False
    assert auth.sharing_enabled() is False
    assert not (tmp_path / "chatgpt" / "profile.json").exists()
    router = ModelRouter(ProviderRegistry(), EnvironmentCredentials({}, [ChatGPTSignIn(ChatGPTService(auth))]))
    with pytest.raises(ModelRouteError, match="OPENAI_API_KEY or sign in with ChatGPT"):
        router.route("gpt-4o")


class _SignedIn:
    """A ChatGPT sign-in whose token changes on each ask."""

    def __init__(self, sharing: bool = True, fail: bool = False) -> None:
        self.sharing = sharing
        self.fail = fail
        self.asked = 0

    def sharing_enabled(self) -> bool:
        return self.sharing

    def access_token(self) -> str:
        if self.fail:
            raise ChatGPTAuthError("ChatGPT sign-in has expired; sign in again")
        self.asked += 1
        return f"bearer-{self.asked}"


def _router(environ, chatgpt=None) -> ModelRouter:
    sign_ins = [ChatGPTSignIn(chatgpt)] if chatgpt is not None else []
    return ModelRouter(ProviderRegistry(), EnvironmentCredentials(environ, sign_ins))


def test_router_uses_chatgpt_only_when_openai_has_no_key():
    route = _router({}, _SignedIn()).route("gpt-4o")
    assert route.auth == "chatgpt"
    assert route.api_key == "bearer-1"
    assert route.base_url == "https://api.openai.com/v1"
    assert route.protocol == "responses"
    assert route.fixed_protocol == "responses" and route.refreshes

    keyed = _router({"OPENAI_API_KEY": "sk-live"}, _SignedIn()).route("gpt-4o")
    assert keyed.auth == "api_key"
    assert keyed.api_key == "sk-live"

    assert _router({"OPENAI_API_KEY": "  "}, _SignedIn()).route("gpt-4o").auth == "chatgpt"
    with pytest.raises(ModelRouteError, match="OPENAI_API_KEY"):
        _router({}, _SignedIn(sharing=False)).route("gpt-4o")
    # A sign-in never unlocks another provider.
    with pytest.raises(ModelRouteError, match="ANTHROPIC_API_KEY"):
        _router({}, _SignedIn()).route("claude-opus-5-5")


def test_an_expired_sign_in_is_a_route_error_that_says_what_to_do():
    with pytest.raises(ModelRouteError, match="sign in with ChatGPT again"):
        _router({}, _SignedIn(fail=True)).route("gpt-4o")


def test_openai_is_ready_with_chatgpt_without_claiming_the_key_is_set():
    router = _router({}, _SignedIn())
    state = router.state(router.providers.get("openai"))
    assert state.status == "ready" and state.credential is not None and state.credential.kind == "chatgpt"
    assert "gpt-6.2-astra" in router.presets()


def _chatgpt_route(token: str, ref: str = "gpt-4o") -> ModelRoute:
    return ModelRoute(ref, ref, "openai", "https://api.openai.com/v1", token, "responses", 128_000, auth="chatgpt",
        fixed_protocol="responses", refreshes=True,
    )


def test_chatgpt_rejects_chat_transport_and_the_token_rotates():
    with pytest.raises(ModelRouteError, match="responses"):
        LLMClient.for_route(_chatgpt_route("tok"), transport="chat")
    client = LLMClient.for_route(_chatgpt_route("first"))
    assert client.transport_name == "responses"
    client.router = lambda ref: _chatgpt_route("second", ref)
    client._refresh_credential()
    assert client._api_key == "second"


def _key_route(key: str, ref: str = "acme/m") -> ModelRoute:
    return ModelRoute(ref, "m", "acme", "https://acme.test/v1", key, "chat", 128_000)


def test_a_replaced_key_is_used_by_the_next_request():
    client = LLMClient.for_route(_key_route("old"))
    client.router = lambda ref: _key_route("new", ref)
    client._refresh_credential()
    assert client._api_key == "new" and client.transport_name == "chat"

    def gone(_ref):
        raise ModelRouteError("switched off")

    client.router = gone  # a session that is open goes on with what it has
    client._refresh_credential()
    assert client._api_key == "new"


def test_usage_limit_error_points_at_chatgpt_settings():
    error = type("Err", (), {"status_code": 429, "body": {
        "error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "limit"},
    }})()
    text = describe_model_error(error)
    assert "ChatGPT plan usage limit" in text
    assert "chatgpt.com" in text


def test_wright_processes_that_find_the_token_expired_refresh_it_once(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.content.decode())
        time.sleep(0.2)
        return httpx.Response(200, json=_token_payload(access_token="access-2", refresh_token="refresh-2"))

    store = ChatGPTStore(tmp_path)
    profile = profile_from_token_response(
        _token_payload(), identity={"email": "ada@example.com"}, client_id="oaiapp_1",
        host_id=store.host_id(), scopes=("chatgpt.tokens.use.direct",),
    )
    store.save_profile(replace(profile, expires_at=0))
    # Each has its own LocalChatGPTAuth, as separate processes would.
    with ThreadPoolExecutor(4) as pool:
        tokens = list(pool.map(lambda _: _auth(tmp_path, handler).access_token(), range(4)))
    assert tokens == ["access-2"] * 4
    assert len(seen) == 1


CALLBACK = "http://127.0.0.1:1455/auth/callback"


def _asked(url):
    return dict(httpx.URL(url).params)


def _registered_before(request: httpx.Request) -> httpx.Response:
    """As ChatGPT answers for an account that this host is registered for: a second registration is refused."""
    handler = _registered_before
    handler.seen = [*getattr(handler, "seen", []), request]
    refused = len(handler.seen) == 1
    return httpx.Response(400, json={"error": "invalid_grant"}) if refused else httpx.Response(200, json=_token_payload())


def test_after_a_refused_code_the_next_sign_in_uses_the_id_that_was_issued(tmp_path):
    _registered_before.seen = []
    auth = _auth(tmp_path, _registered_before)
    asked = _asked(auth.start_login(CALLBACK))
    with pytest.raises(ChatGPTAuthError, match="invalid_grant"):
        auth.finish_login({"state": asked["state"], "code": "one", "client_id": "oaiapp_1"})

    again = _asked(auth.start_login(CALLBACK))
    assert again["client_id"] == "oaiapp_1" and "agent_name_hint" not in again
    assert auth.finish_login({"state": again["state"], "code": "two"}).connected


def test_signing_out_keeps_the_id_for_the_next_sign_in(tmp_path):
    auth = _auth(tmp_path, lambda _request: httpx.Response(200, json=_token_payload()))
    asked = _asked(auth.start_login(CALLBACK))
    auth.finish_login({"state": asked["state"], "code": "one", "client_id": "oaiapp_1"})
    auth.logout()
    assert not auth.status().connected

    again = _asked(auth.start_login(CALLBACK))
    assert again["client_id"] == "oaiapp_1" and "id_token_hint" not in again
    # Nothing came back: the id may be one that ChatGPT no longer knows, so it is not tried for ever.
    assert _asked(auth.start_login(CALLBACK))["client_id"] == "dynamic_agent_client"


def test_signing_in_from_the_terminal_goes_on_by_itself_after_a_refused_code(tmp_path):
    _registered_before.seen = []
    opened = []

    def browser(url):
        asked = _asked(url)
        opened.append(asked["client_id"])
        httpx.get(asked["redirect_uri"], params={"state": asked["state"], "code": "c", "client_id": "oaiapp_1"})
        return True

    auth = _auth(tmp_path, _registered_before)
    auth._open_browser = browser
    shown = []
    assert auth.login_loopback(timeout=5, on_url=shown.append).connected
    assert opened == ["dynamic_agent_client", "oaiapp_1"]
    # Each page can be copied too, where the browser does not open by itself.
    assert [_asked(url)["client_id"] for url in shown] == opened
