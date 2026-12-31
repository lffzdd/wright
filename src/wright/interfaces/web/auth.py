"""Signing in to the console of this computer: an address with a token once, then a cookie that outlives restarts."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from fastapi import Response

from ...core.file_lock import FileLock
from ...core.json_file import replace_text
from ...core.logger import get_logger
from ...core.paths import web_secret_path

logger = get_logger(__name__)

COOKIE_NAME = "wright_web_session"
# A browser that is used stays signed in: past half of this it gets a new cookie.
_SESSION_SECONDS = 30 * 24 * 3600
# An address made for one browser to open right away.
_LOGIN_SECONDS = 300


def web_secret() -> bytes:
    """What this user's consoles sign with, made on first use. Whoever can read it can sign in; deleting it signs everyone out."""
    target = web_secret_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(target.with_name(f"{target.name}.lock")):
            known = target.read_text(encoding="utf-8").strip() if target.exists() else ""
            if len(known) < 40:
                known = secrets.token_urlsafe(32)
                replace_text(target, known + "\n", mode=0o600)
        return known.encode()
    except (OSError, ValueError) as exc:
        logger.warning("browsers will have to sign in again after a restart: %s", exc)
        return secrets.token_bytes(32)


class BootstrapAuth:
    """Tokens are signed, not remembered, so every console with the same ``secret`` knows them."""

    def __init__(self, bootstrap_token: str | None = None, *, secret: bytes | None = None) -> None:
        # Browsers share cookies between the ports of one host. Consoles with one secret know each other's, so the
        # port may change; one with another secret, such as a server's reached through SSH, needs a name of its own.
        self.cookie_name = COOKIE_NAME if secret is None else f"{COOKIE_NAME}_{hashlib.sha256(secret).hexdigest()[:8]}"
        self.bootstrap_token = bootstrap_token or secrets.token_urlsafe(32)
        self._secret = secret or secrets.token_bytes(32)

    def login_token(self) -> str:
        """Signs in like the token of the address, for a few minutes."""
        return self._sign("login", _LOGIN_SECONDS)

    def exchange(self, candidate: str) -> str | None:
        if not hmac.compare_digest(candidate.encode(), self.bootstrap_token.encode()) and not self._left("login", candidate):
            return None
        return self._sign("session", _SESSION_SECONDS)

    def valid(self, candidate: str | None) -> bool:
        return self._left("session", candidate) > 0

    def renewed(self, candidate: str | None) -> str | None:
        """A new token for one that is past half its time."""
        return self._sign("session", _SESSION_SECONDS) if 0 < self._left("session", candidate) < _SESSION_SECONDS / 2 else None

    def remember(self, response: Response, session: str) -> None:
        response.set_cookie(
            self.cookie_name, session, max_age=_SESSION_SECONDS, httponly=True, samesite="strict", secure=False, path="/",
        )

    def _sign(self, kind: str, seconds: int) -> str:
        said = f"{int(time.time()) + seconds}.{secrets.token_urlsafe(12)}"
        return f"{said}.{self._mac(kind, said)}"

    def _left(self, kind: str, candidate: str | None) -> float:
        """The seconds a token is still good for; 0 for one that is not from here."""
        said, _, mac = (candidate or "").rpartition(".")
        if not hmac.compare_digest(mac.encode(), self._mac(kind, said).encode()):
            return 0
        return max(0.0, int(said.partition(".")[0]) - time.time())

    def _mac(self, kind: str, said: str) -> str:
        return hmac.new(self._secret, f"{kind}.{said}".encode(), hashlib.sha256).hexdigest()
