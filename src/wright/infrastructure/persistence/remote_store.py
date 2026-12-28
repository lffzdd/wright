"""This computer's keys for being reached from a phone, and the phones that may do so.

In ``~/.wright/remote``, which commands of the agent can neither read nor write. Every console on this computer may
change it; the one that talks to the phones notices.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...core import noise
from ...core.json_file import changing_json, replace_text
from ...core.lazy_import import lazy_module
from ...core.paths import remote_dir

ed25519 = lazy_module("cryptography.hazmat.primitives.asymmetric.ed25519")

INVITATION_SECONDS = 600


def encoded(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def decoded(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def channel_of(public: bytes) -> str:
    """The address at the relay that belongs to a key. Only who has the key can answer there."""
    return encoded(hashlib.sha256(public).digest()[:16])


@dataclass(frozen=True)
class Identity:
    noise_key: bytes
    signing_key: bytes
    # For notifications: the push services accept messages of this key only.
    push_key: bytes

    @property
    def signer(self) -> Any:
        return ed25519.Ed25519PrivateKey.from_private_bytes(self.signing_key)

    @property
    def signing_public(self) -> bytes:
        return self.signer.public_key().public_bytes_raw()

    @property
    def public(self) -> bytes:
        return noise.public_key(self.noise_key)

    @property
    def channel(self) -> str:
        return channel_of(self.signing_public)


@dataclass(frozen=True)
class Device:
    key: str
    name: str
    paired_at: float
    seen_at: float
    push: dict[str, Any] | None


class RemoteStore:
    def __init__(self, folder: Path | None = None) -> None:
        self._folder = folder or remote_dir()
        self._devices: tuple[object, dict[str, Any]] = (None, {})

    @property
    def _devices_path(self) -> Path:
        return self._folder / "devices.json"

    def identity(self) -> Identity:
        """The keys, made at the first call."""
        self._folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with changing_json(self._folder / "identity.json") as stored:
            for name in ("noise", "signing", "push"):
                if name not in stored:
                    stored[name] = encoded(noise.new_key() if name == "noise" else secrets.token_bytes(32))
            return Identity(*(decoded(stored[name]) for name in ("noise", "signing", "push")))

    # The phones

    def _read(self) -> dict[str, Any]:
        """The file, read again only when it changed."""
        try:
            found = self._devices_path.stat()
            stamp = (found.st_mtime_ns, found.st_ino, found.st_size)
            if stamp != self._devices[0]:
                self._devices = (stamp, json.loads(self._devices_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            self._devices = (None, {})  # without the list nobody gets in
        return self._devices[1]

    def _changing(self) -> Any:
        self._folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        return changing_json(self._devices_path)

    def devices(self) -> list[Device]:
        rows = self._read().get("devices", {})
        return sorted((_device(key, row) for key, row in rows.items()), key=lambda item: item.paired_at)

    def device(self, key: str) -> Device | None:
        row = self._read().get("devices", {}).get(key)
        return _device(key, row) if row else None

    def seen(self, key: str) -> None:
        self._update(key, seen_at=time.time())

    def set_push(self, key: str, push: dict[str, Any] | None) -> None:
        self._update(key, push=push)

    def _update(self, key: str, **values: Any) -> None:
        with self._changing() as stored:
            if key in stored.get("devices", {}):
                stored["devices"][key].update(values)

    def remove(self, key: str) -> bool:
        with self._changing() as stored:
            known = stored.get("devices", {}).pop(key, None) is not None
            # What was given to it to pair again with goes too.
            stored["invitations"] = {
                name: item for name, item in stored.get("invitations", {}).items() if item.get("for") != key
            }
            return known

    # Invitations: a secret in a code on the screen, good for one phone

    def invite(self, *, instead_of: str = "") -> tuple[str, float]:
        """A new secret and when it expires. With ``instead_of`` it only moves that phone to another key."""
        secret, now = secrets.token_urlsafe(24), time.time()
        with self._changing() as stored:
            kept = {name: item for name, item in stored.get("invitations", {}).items() if item["expires_at"] > now}
            kept[_hashed(secret)] = {"expires_at": now + INVITATION_SECONDS, "for": instead_of}
            stored["invitations"] = kept
        return secret, now + INVITATION_SECONDS

    def invited(self, secret: str) -> bool:
        item = self._read().get("invitations", {}).get(_hashed(secret))
        return item is not None and item["expires_at"] > time.time()

    def redeem(self, secret: str, key: str, name: str) -> bool:
        """Take the phone in, once per secret."""
        now = time.time()
        with self._changing() as stored:
            item = stored.setdefault("invitations", {}).pop(_hashed(secret), None)
            devices = stored.setdefault("devices", {})
            if item is None or item["expires_at"] <= now or (item["for"] and item["for"] not in devices):
                return False
            if item["for"]:
                devices.pop(item["for"])
            devices[key] = {
                "push": None, **devices.get(key, {}), "name": " ".join(name.split())[:60] or "?", "paired_at": now, "seen_at": now,
            }
            return True

    # What the relay asks of computers, if it asks for anything

    def password(self) -> str:
        try:
            return str(json.loads((self._folder / "relay.json").read_text(encoding="utf-8"))["password"])
        except (OSError, ValueError, KeyError):
            return ""

    def set_password(self, password: str) -> None:
        self._folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        replace_text(self._folder / "relay.json", json.dumps({"password": password}), mode=0o600)

    # How the connection is doing, for the other consoles

    def set_status(self, **values: Any) -> None:
        self._folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        replace_text(self._folder / "status.json", json.dumps(values), mode=0o600)

    def status(self) -> dict[str, Any]:
        try:
            return json.loads((self._folder / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}


def _hashed(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _device(key: str, row: dict[str, Any]) -> Device:
    return Device(key, str(row["name"]), float(row["paired_at"]), float(row["seen_at"]), row.get("push"))


__all__ = ["INVITATION_SECONDS", "Device", "Identity", "RemoteStore", "channel_of", "decoded", "encoded"]
