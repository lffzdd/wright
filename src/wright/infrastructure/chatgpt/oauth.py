"""Sign in with ChatGPT: PKCE, loopback callback, token refresh, JWKS."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import webbrowser
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from ...core.lazy_import import lazy_module
from ...core.loopback import LoopbackHTTPServer
from ...domain.gateway.chatgpt import ChatGPTAuthError
from ...domain.model.chatgpt import (
    APP_NAME,
    CALLBACK_PATH,
    ChatGPTStatus,
    disconnected,
)
from .store import ChatGPTProfile, ChatGPTStore, profile_from_token_response

# Loaded by the first request sent from here.
httpx = lazy_module("httpx")

AUTHORIZE_URL = "https://auth.openai.com/api/accounts/authorize"
TOKEN_URL = "https://auth.openai.com/api/accounts/oauth/token"
JWKS_URL = "https://auth.openai.com/.well-known/jwks.json"
RESOURCE = "https://api.openai.com/v1"
ISSUER = "https://auth.openai.com"
DYNAMIC_CLIENT = "dynamic_agent_client"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
_jwks: Any = None


class CodeRefused(ChatGPTAuthError):
    """ChatGPT did not take the code of a first registration. The id it issued is kept for the next attempt."""


@dataclass
class PendingLogin:
    state: str
    nonce: str
    verifier: str
    redirect_uri: str
    client_id: str
    reauthorization: bool


class LocalChatGPTAuth:
    def __init__(
        self,
        home: Path | None = None,
        *,
        http: httpx.Client | None = None,
        open_browser: Callable[[str], bool] | None = None,
        verify_id_token: Callable[..., Mapping[str, Any]] | None = None,
    ) -> None:
        self._store = ChatGPTStore(home)
        self._http = http
        self._open_browser = open_browser or webbrowser.open
        self._verify = verify_id_token or verify_id_token_jwt
        self._pending: PendingLogin | None = None
        self._login_error = ""
        self._lock = threading.Lock()

    def status(self) -> ChatGPTStatus:
        profile = self._store.load_profile()
        status = disconnected() if profile is None else ChatGPTStatus(
            connected=True, sharing=profile.sharing, email=profile.email,
        )
        return replace(status, login_error=self._login_error)

    def sharing_enabled(self) -> bool:
        profile = self._store.load_profile()
        return bool(profile is not None and profile.sharing)

    def access_token(self) -> str:
        profile = self._require_sharing()
        if not profile.expired():
            return profile.access_token
        # A refresh token works once. Every Wright process shares this sign-in, so
        # one refreshes and the others wait and take what it saved.
        with self._store.refresh_lock():
            profile = self._require_sharing()
            if not profile.expired():
                return profile.access_token
            return self._refresh(profile).access_token

    def start_login(self, redirect_uri: str) -> str:
        uri = _loopback_redirect(redirect_uri)
        profile = self._store.load_profile()
        host_id = self._store.host_id()
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        if profile is not None:
            client_id = profile.client_id
        else:
            client_id = self._store.take_client() or DYNAMIC_CLIENT
        reauthorization = client_id != DYNAMIC_CLIENT
        query = {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": uri,
            "scope": SCOPE,
            "resource": RESOURCE,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": _challenge(verifier),
            "ext_agent_host_id": host_id,
        }
        if reauthorization:
            if profile is not None and profile.id_token:
                query["id_token_hint"] = profile.id_token
            if profile is not None and profile.email:
                query["login_hint"] = profile.email
        else:
            query["agent_name_hint"] = APP_NAME
        with self._lock:
            self._login_error = ""
            self._pending = PendingLogin(
                state=state, nonce=nonce, verifier=verifier, redirect_uri=uri,
                client_id=client_id, reauthorization=reauthorization,
            )
        return f"{AUTHORIZE_URL}?{urlencode(query)}"

    def finish_login(self, params: Mapping[str, str]) -> ChatGPTStatus:
        """Finish a browser sign-in; a failure is kept for the page that is waiting on it."""
        try:
            return self._finish_login(params)
        except ChatGPTAuthError as exc:
            self._login_error = str(exc)
            raise

    def _finish_login(self, params: Mapping[str, str]) -> ChatGPTStatus:
        with self._lock:
            pending = self._pending
            self._pending = None
        if pending is None:
            raise ChatGPTAuthError("No ChatGPT sign-in is in progress")
        if not hmac.compare_digest(params.get("state") or "", pending.state):
            raise ChatGPTAuthError("ChatGPT sign-in state did not match")
        error = params.get("error")
        if error:
            if error == "access_denied":
                raise ChatGPTAuthError("ChatGPT sign-in was denied")
            raise ChatGPTAuthError(f"ChatGPT sign-in failed: {error}")
        code = params.get("code") or ""
        if not code:
            raise ChatGPTAuthError("ChatGPT sign-in did not return an authorization code")
        issued = params.get("client_id") or ""
        if pending.reauthorization:
            if issued and issued != pending.client_id:
                raise ChatGPTAuthError("ChatGPT returned a different application than the one signed in")
            client_id = pending.client_id
        else:
            if not issued or issued == DYNAMIC_CLIENT:
                raise ChatGPTAuthError("ChatGPT did not issue an application id")
            client_id = issued
            self._store.keep_client(client_id)
        try:
            payload = self._token_request({
                "grant_type": "authorization_code",
                "client_id": client_id,
                "code": code,
                "code_verifier": pending.verifier,
                "redirect_uri": pending.redirect_uri,
                "resource": RESOURCE,
            })
        except ChatGPTAuthError as exc:
            if "invalid_grant" in str(exc) and not pending.reauthorization:
                raise CodeRefused(str(exc)) from exc
            raise
        identity = self._verify(
            str(payload.get("id_token") or ""),
            audience=client_id,
            nonce=pending.nonce,
        )
        if pending.reauthorization:
            previous = self._store.load_profile()
            if previous is not None and previous.subject != str(identity.get("sub") or ""):
                raise ChatGPTAuthError("ChatGPT returned a different account than the one signed in")
        scopes = _scopes(payload.get("scope") or params.get("scope") or "")
        profile = profile_from_token_response(
            payload, identity=identity, client_id=client_id,
            host_id=self._store.host_id(), scopes=scopes,
        )
        self._store.save_profile(profile)
        return self.status()

    def login_loopback(self, *, timeout: float = 300, on_url: Callable[[str], None] | None = None) -> ChatGPTStatus:
        try:
            return self._login_once(timeout, on_url)
        except CodeRefused:
            return self._login_once(timeout, on_url)

    def _login_once(self, timeout: float, on_url: Callable[[str], None] | None) -> ChatGPTStatus:
        listener = LoopbackListener()
        listener.start()
        try:
            url = self.start_login(listener.redirect_uri)
            if on_url is not None:
                on_url(url)
            self._open_browser(url)
            return self.finish_login(listener.wait(timeout))
        finally:
            listener.stop()

    def logout(self) -> None:
        with self._lock:
            self._pending = None
        if (profile := self._store.load_profile()) is not None:
            self._store.keep_client(profile.client_id)
        self._store.clear_profile()

    def _require_sharing(self) -> ChatGPTProfile:
        profile = self._store.load_profile()
        if profile is None:
            raise ChatGPTAuthError("Not signed in with ChatGPT")
        if not profile.sharing:
            raise ChatGPTAuthError("ChatGPT plan usage is not enabled for Wright")
        return profile

    def _refresh(self, profile: ChatGPTProfile) -> ChatGPTProfile:
        if not profile.refresh_token:
            raise ChatGPTAuthError("ChatGPT sign-in has expired; sign in again")
        payload = self._token_request({
            "grant_type": "refresh_token",
            "client_id": profile.client_id,
            "refresh_token": profile.refresh_token,
            "resource": RESOURCE,
        })
        scopes = _scopes(payload.get("scope") or " ".join(profile.scopes))
        identity = {
            "email": profile.email,
            "iss": profile.issuer,
            "sub": profile.subject,
        }
        if payload.get("id_token"):
            identity = dict(self._verify(
                str(payload.get("id_token") or ""),
                audience=profile.client_id,
                nonce=None,
            ))
        updated = profile_from_token_response(
            {**payload, "refresh_token": payload.get("refresh_token") or profile.refresh_token},
            identity=identity,
            client_id=profile.client_id,
            host_id=profile.ext_agent_host_id or self._store.host_id(),
            scopes=scopes or profile.scopes,
        )
        self._store.save_profile(updated)
        return updated

    def _token_request(self, body: Mapping[str, str]) -> dict[str, Any]:
        try:
            with self._session() as client:
                response = client.post(TOKEN_URL, data=dict(body), timeout=20.0)
        except httpx.HTTPError as exc:
            raise ChatGPTAuthError(f"Could not reach ChatGPT sign-in: {exc}") from exc
        if response.status_code != 200:
            detail = _error_text(response)
            raise ChatGPTAuthError(f"ChatGPT sign-in token request failed: {detail}")
        try:
            payload = response.json()
        except json.JSONDecodeError as exc:
            raise ChatGPTAuthError("ChatGPT sign-in returned a non-JSON token response") from exc
        if not isinstance(payload, dict) or not payload.get("access_token"):
            raise ChatGPTAuthError("ChatGPT sign-in did not return an access token")
        return payload

    @contextmanager
    def _session(self) -> Iterator[httpx.Client]:
        if self._http is not None:
            yield self._http
            return
        with httpx.Client() as client:
            yield client


class LoopbackListener:
    """One-shot HTTP listener on 127.0.0.1 for ``/auth/callback``."""

    def __init__(self) -> None:
        self._done = threading.Event()
        self._params: dict[str, str] = {}
        this = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path != CALLBACK_PATH:
                    self.send_error(404)
                    return
                query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
                this._params = query
                this._done.set()
                body = _callback_html(query)
                payload = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._httpd = LoopbackHTTPServer(("127.0.0.1", 0), Handler)
        self.redirect_uri = f"http://127.0.0.1:{self._httpd.server_port}{CALLBACK_PATH}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def wait(self, timeout: float) -> dict[str, str]:
        if not self._done.wait(timeout):
            raise ChatGPTAuthError("Timed out waiting for ChatGPT sign-in")
        return self._params

    def stop(self) -> None:
        self._httpd.shutdown()
        self._thread.join(timeout=2)


def verify_id_token_jwt(token: str, *, audience: str, nonce: str | None) -> Mapping[str, Any]:
    if not token:
        raise ChatGPTAuthError("ChatGPT did not return a verifiable identity")
    import jwt
    from jwt import PyJWKClient

    global _jwks
    if _jwks is None:
        _jwks = PyJWKClient(JWKS_URL)
    try:
        key = _jwks.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            audience=audience,
            issuer=ISSUER,
            options={"verify_nonce": False},
        )
    except jwt.PyJWTError as exc:
        raise ChatGPTAuthError(f"ChatGPT identity token was invalid: {exc}") from exc
    if nonce is not None and str(claims.get("nonce") or "") != nonce:
        raise ChatGPTAuthError("ChatGPT identity token nonce did not match")
    if not claims.get("sub"):
        raise ChatGPTAuthError("ChatGPT identity token had no subject")
    return claims


def callback_html(params: Mapping[str, str]) -> str:
    return _callback_html(params)


def _callback_html(params: Mapping[str, str]) -> str:
    if params.get("error"):
        message = "Sign-in did not finish. You can close this window."
    else:
        # Wright still has to get the sign-in with what came back, and can fail to.
        message = "You can close this window. Wright shows whether you are signed in."
    return (
        "<!doctype html><meta charset=utf-8><title>Wright</title>"
        f"<p>{message}</p>"
    )


def _loopback_redirect(redirect_uri: str) -> str:
    parsed = urlparse(redirect_uri)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.path != CALLBACK_PATH:
        raise ChatGPTAuthError("ChatGPT sign-in must return to http://127.0.0.1:<port>/auth/callback")
    return redirect_uri


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _scopes(raw: object) -> tuple[str, ...]:
    text = str(raw or "").replace("+", " ")
    return tuple(part for part in text.split() if part)


def _error_text(response: httpx.Response) -> str:
    try:
        data = response.json()
    except json.JSONDecodeError:
        return f"HTTP {response.status_code}"
    if isinstance(data, dict):
        return str(data.get("error_description") or data.get("error") or f"HTTP {response.status_code}")
    return f"HTTP {response.status_code}"


__all__ = [
    "AUTHORIZE_URL",
    "CALLBACK_PATH",
    "LocalChatGPTAuth",
    "LoopbackListener",
    "callback_html",
    "verify_id_token_jwt",
]
