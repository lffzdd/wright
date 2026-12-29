"""Reaching the console from a phone: the settings of it, the paired phones, and the console that serves them."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from ...common.errors import coded
from ...core.file_lock import FileLock, FileLockUnavailable
from ...core.lazy_import import lazy_module
from ...core.logger import get_logger
from ...core.paths import remote_dir
from ...domain.model.settings import SettingsError
from ...infrastructure.persistence.remote_store import RemoteStore, encoded
from ...infrastructure.remote import push
from ...infrastructure.remote.bridge import Console, RemoteBridge
from .settings import settings_service

httpx = lazy_module("httpx")
logger = get_logger(__name__)

_POLL_SECONDS = 1.0
_LOOK_SECONDS = 3.0
_RETRY_SECONDS = 600
_LOCAL = {"127.0.0.1", "localhost", "::1"}


class RemoteError(ValueError):
    """Remote access cannot be set up like that. Raised with a stable code."""


def relay_address(text: str) -> str:
    """The address of a relay as it is stored; empty for none. Raises ``RemoteError``."""
    text = text.strip()
    if not text:
        return ""
    if "://" not in text:
        text = f"https://{text}"
    try:
        parts = urlsplit(text)
        host, _ = parts.hostname, parts.port
    except ValueError:
        host = None
    if not host or parts.path.strip("/") or parts.query or parts.fragment or parts.username:
        raise coded(RemoteError("this is not the address of a server"), "error.remote_address")
    if parts.scheme != "https" and not (parts.scheme == "http" and host in _LOCAL):
        raise coded(RemoteError("the relay needs an https address"), "error.remote_https")
    return f"{parts.scheme}://{parts.netloc}"


class RemoteAccess:
    """What the settings page and the command line show and change, in whichever process they run."""

    def __init__(self, store: RemoteStore | None = None) -> None:
        self._store = store or RemoteStore()

    def view(self) -> dict[str, Any]:
        settings = settings_service(None).load().remote
        status = self._store.status() if settings.enabled and settings.relay else {}
        state = str(status.get("state") or "off")
        if state != "off" and not _served():
            state = "off"  # the process that wrote it is gone
        return {
            "enabled": settings.enabled, "relay": settings.relay, "has_password": bool(self._store.password()),
            "state": state, "problem": str(status.get("problem") or "") if state == "failed" else "",
            "devices": [{
                "id": device.key, "name": device.name, "paired_at": device.paired_at, "seen_at": device.seen_at,
                "notifications": device.push is not None,
            } for device in self._store.devices()],
        }

    def change(self, *, enabled: bool | None = None, relay: str | None = None, password: str | None = None) -> None:
        service = settings_service(None)
        address = relay_address(relay) if relay is not None else service.load().remote.relay
        if enabled and not address:
            raise coded(RemoteError("enter the address of a relay first"), "error.remote_no_relay")
        if password is not None:
            self._store.set_password(password)
        if relay is not None:
            service.update("user", "remote.relay", address)
        if enabled is not None:
            service.update("user", "remote.enabled", enabled)

    def invite(self) -> dict[str, Any]:
        """The address for one new phone, to be shown as a code. It works once and not for long."""
        if self.view()["state"] != "connected":
            raise coded(RemoteError("this computer is not connected to the relay"), "error.remote_not_connected")
        identity = self._store.identity()
        secret, expires = self._store.invite()
        relay = settings_service(None).load().remote.relay
        return {
            "url": f"{relay}/c/{identity.channel}/#k={encoded(identity.public)}&i={secret}", "expires_at": expires,
        }

    def remove(self, device: str) -> bool:
        return self._store.remove(device)


def _lock(*, blocking: bool = False) -> FileLock:
    return FileLock(remote_dir() / "serving.lock", blocking=blocking)


def _served() -> bool:
    lock = _lock()
    try:
        lock.acquire()
    except FileLockUnavailable:
        return True
    lock.release()
    return False


class RemoteHost:
    """Keeps the phones connected with this console while remote access is on. One console of the computer does it.

    ``look`` gives what a phone should be told about now; it is asked only while a phone wants to be told.
    """

    def __init__(self, url: str, cookie: str, *, version: str, look: Callable[[], Iterable[dict[str, Any]]]) -> None:
        self._console = Console(url, cookie)
        self._version = version
        self._look = look
        # What the push service did not take: the phone, the message and until when it is still worth sending.
        self._unsent: list[tuple[str, dict[str, Any], float]] = []
        self._store = RemoteStore()
        self._bridge: RemoteBridge | None = None
        self._serving: tuple[str, str] | None = None
        self._lock: FileLock | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="remote-host", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(10)

    def _run(self) -> None:
        looked = 0.0
        try:
            while not self._stop.wait(_POLL_SECONDS):
                try:
                    self._follow(self._wanted())
                    if self._bridge is not None and time.monotonic() - looked >= _LOOK_SECONDS:
                        looked = time.monotonic()
                        self._tell()
                except Exception:
                    logger.exception("could not look after the phones")
        finally:
            self._follow(None)

    def _wanted(self) -> tuple[str, str] | None:
        try:
            settings = settings_service(None).load().remote
            if settings.enabled and settings.relay:
                return relay_address(settings.relay), self._store.password()
        except (OSError, RemoteError, SettingsError):
            pass  # unreadable settings let nobody in
        return None

    def _follow(self, wanted: tuple[str, str] | None) -> None:
        if wanted == self._serving:
            return
        if self._bridge is not None:
            self._bridge.stop()
            self._bridge = None
        self._serving = None
        if wanted is None:
            if self._lock is not None:
                self._lock.release()
                self._lock = None
            return
        if self._lock is None:
            remote_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
            lock = _lock()
            try:
                lock.acquire()
            except FileLockUnavailable:
                return  # another console does it
            self._lock = lock
        self._bridge = RemoteBridge(self._store, *wanted, self._console, version=self._version)
        self._bridge.start()
        self._serving = wanted

    def _tell(self) -> None:
        assert self._bridge is not None
        listening = [device for device in self._store.devices() if device.push]
        if not listening:
            return
        messages = list(self._look())
        looking = self._bridge.looking()
        waiting = [device for device in listening if device.key not in looking]
        unsent, self._unsent = self._unsent, []
        now = time.monotonic()
        sending = [(device, message, until) for key, message, until in unsent for device in waiting if device.key == key and now < until]
        sending += [(device, message, now + _RETRY_SECONDS) for device in waiting for message in messages]
        if not sending:
            return
        key = self._store.identity().push_key
        with httpx.Client(timeout=15) as client:
            gone = set()
            for device, message, until in sending:
                if device.key in gone:
                    continue
                try:
                    push.send(device.push or {}, message, key, client=client)
                except push.PushGone:
                    self._store.set_push(device.key, None)
                    gone.add(device.key)
                except httpx.HTTPError as exc:
                    self._unsent.append((device.key, message, until))
                    logger.warning("a phone could not be notified, trying again: %s", type(exc).__name__)
                except ValueError as exc:
                    logger.warning("a phone could not be notified: %s", type(exc).__name__)


__all__ = ["RemoteAccess", "RemoteError", "RemoteHost", "relay_address"]
