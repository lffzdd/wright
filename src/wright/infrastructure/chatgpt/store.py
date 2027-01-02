"""Owner-only ChatGPT host id and profile under ``~/.wright/chatgpt/``."""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ...core.file_lock import FileLock
from ...core.json_file import replace_text
from ...core.paths import wright_home
from ...domain.model.chatgpt import SHARING_SCOPE

_LOCK = threading.RLock()
_REFRESH_LOCK = threading.Lock()
_REFRESH_SKEW = 120


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class ChatGPTProfile:
    email: str
    issuer: str
    subject: str
    client_id: str
    ext_agent_host_id: str
    id_token: str
    access_token: str
    refresh_token: str
    token_type: str
    expires_in: int
    scopes: tuple[str, ...]
    saved_at: str
    expires_at: float

    @property
    def sharing(self) -> bool:
        return SHARING_SCOPE in self.scopes

    def expired(self, *, skew: int = _REFRESH_SKEW) -> bool:
        return _now().timestamp() + skew >= self.expires_at

    def as_record(self) -> dict[str, Any]:
        return {
            "email": self.email,
            "issuer": self.issuer,
            "subject": self.subject,
            "client_id": self.client_id,
            "ext_agent_host_id": self.ext_agent_host_id,
            "id_token": self.id_token,
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "token_type": self.token_type,
            "expires_in": self.expires_in,
            "scopes": list(self.scopes),
            "saved_at": self.saved_at,
            "expires_at": self.expires_at,
        }


class ChatGPTStore:
    def __init__(self, home: Path | None = None) -> None:
        self._home = home

    def root(self) -> Path:
        return (self._home or wright_home()) / "chatgpt"

    def host_id(self) -> str:
        path = self.root() / "host.json"
        data = self._read(path)
        found = str(data.get("ext_agent_host_id") or "").strip()
        if found:
            return found
        host_id = f"urn:uuid:{uuid.uuid4()}"
        self._write(path, {"ext_agent_host_id": host_id})
        return host_id

    def load_profile(self) -> ChatGPTProfile | None:
        data = self._read(self.root() / "profile.json")
        if not data:
            return None
        try:
            return _profile(data)
        except (KeyError, TypeError, ValueError):
            return None

    def save_profile(self, profile: ChatGPTProfile) -> None:
        self._write(self.root() / "profile.json", profile.as_record())

    @contextmanager
    def refresh_lock(self) -> Iterator[None]:
        """Held across one token refresh, by one thread of one process."""
        with _REFRESH_LOCK, FileLock(self.root() / "refresh.lock"):
            yield

    def clear_profile(self) -> None:
        path = self.root() / "profile.json"
        with _LOCK, FileLock(path.with_name(f"{path.name}.lock")):
            path.unlink(missing_ok=True)

    def keep_client(self, client_id: str) -> None:
        """The id this host is registered with. It is no secret, and ChatGPT refuses to register the host again."""
        self._write(self.root() / "client.json", {"client_id": client_id})

    def take_client(self) -> str:
        """The kept id, for one attempt: ChatGPT may no longer know it."""
        path = self.root() / "client.json"
        found = str(self._read(path).get("client_id") or "")
        with _LOCK, FileLock(path.with_name(f"{path.name}.lock")):
            path.unlink(missing_ok=True)
        return found

    def _read(self, path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, path: Path, data: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, FileLock(path.with_name(f"{path.name}.lock")):
            replace_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", mode=0o600)


def profile_from_token_response(
    payload: Mapping[str, Any],
    *,
    identity: Mapping[str, Any],
    client_id: str,
    host_id: str,
    scopes: tuple[str, ...],
) -> ChatGPTProfile:
    saved_at = _now()
    expires_in = int(payload.get("expires_in") or 3600)
    return ChatGPTProfile(
        email=str(identity.get("email") or ""),
        issuer=str(identity.get("iss") or ""),
        subject=str(identity.get("sub") or ""),
        client_id=client_id,
        ext_agent_host_id=host_id,
        id_token=str(payload.get("id_token") or ""),
        access_token=str(payload.get("access_token") or ""),
        refresh_token=str(payload.get("refresh_token") or ""),
        token_type=str(payload.get("token_type") or "Bearer"),
        expires_in=expires_in,
        scopes=scopes,
        saved_at=saved_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        expires_at=saved_at.timestamp() + expires_in,
    )


def _profile(data: Mapping[str, Any]) -> ChatGPTProfile:
    scopes = data.get("scopes") or []
    if isinstance(scopes, str):
        names = tuple(scopes.split())
    else:
        names = tuple(str(item) for item in scopes)
    expires_at = data.get("expires_at")
    if expires_at is None:
        saved = data.get("saved_at") or ""
        expires_in = int(data.get("expires_in") or 3600)
        try:
            stamp = datetime.strptime(str(saved), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            stamp = _now()
        expires_at = stamp.timestamp() + expires_in
    return ChatGPTProfile(
        email=str(data.get("email") or ""),
        issuer=str(data.get("issuer") or ""),
        subject=str(data.get("subject") or ""),
        client_id=str(data["client_id"]),
        ext_agent_host_id=str(data.get("ext_agent_host_id") or ""),
        id_token=str(data.get("id_token") or ""),
        access_token=str(data["access_token"]),
        refresh_token=str(data.get("refresh_token") or ""),
        token_type=str(data.get("token_type") or "Bearer"),
        expires_in=int(data.get("expires_in") or 3600),
        scopes=names,
        saved_at=str(data.get("saved_at") or ""),
        expires_at=float(expires_at),
    )


__all__ = ["ChatGPTProfile", "ChatGPTStore", "profile_from_token_response"]
