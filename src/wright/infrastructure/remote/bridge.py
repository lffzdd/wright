"""The computer's side: waits at the relay for paired phones and passes what they ask to the console here.

The computer calls out, so no port of it is open. For each phone it makes a connection of its own through the relay,
so one with a slow network holds up nobody else.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import platform
import threading
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ...core.lazy_import import lazy_module
from ...core.logger import get_logger
from ...core.noise import MAX_MESSAGE, Cipher, Responder
from ...domain.policy.remote_access import (
    remote_request_allowed,
    remote_stream_allowed,
)
from ..persistence.remote_store import RemoteStore, encoded
from . import push
from .frames import CHUNK, Kind, frame, parse

if TYPE_CHECKING:
    import httpx
    from websockets.asyncio.client import ClientConnection
else:
    httpx = lazy_module("httpx")
sockets = lazy_module("websockets.asyncio.client")
socket_errors = lazy_module("websockets.exceptions")

logger = get_logger(__name__)

PROTOCOL = b"wright-remote/1 "
_HANDSHAKE_SECONDS = 15.0
_RETRY_SECONDS = (1.0, 2.0, 5.0, 10.0, 30.0)
_WATCH_SECONDS = 1.0
_STREAMS = 64
_HEADERS = ("content-type", "content-disposition", "cache-control")


class RelayRefused(Exception):
    """The relay does not take this computer, and will not without a change."""


@dataclass(frozen=True)
class Console:
    """The local console, and how to be signed in there."""

    url: str
    cookie: str


@dataclass
class _Stream:
    inbox: asyncio.Queue
    task: asyncio.Task


@dataclass(eq=False)
class _Phone:
    key: str
    name: str
    visible: bool = True
    streams: dict[int, _Stream] = field(default_factory=dict)
    tasks: set[asyncio.Task] = field(default_factory=set)


def socket_address(relay: str) -> str:
    return relay.rstrip("/").replace("http", "ws", 1)


class RemoteBridge:
    def __init__(
        self, store: RemoteStore, relay: str, password: str, console: Console, *, version: str,
        name: str = "", retry: tuple[float, ...] = _RETRY_SECONDS,
    ) -> None:
        self._store = store
        self._relay = socket_address(relay)
        self._password = password
        self._console = console
        self._version = version
        self._name = name or platform.node().removesuffix(".local") or "computer"
        self._retry = retry
        self._identity = store.identity()
        self._phones: set[_Phone] = set()
        self._calls: set[asyncio.Task] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._main: asyncio.Task | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="remote-bridge", daemon=True)

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(5)

    def stop(self) -> None:
        loop, main = self._loop, self._main
        if loop is not None and main is not None:
            with contextlib.suppress(RuntimeError):  # it has ended by itself
                loop.call_soon_threadsafe(main.cancel)
        self._thread.join(5)

    def looking(self) -> set[str]:
        """The phones whose page is on the screen right now."""
        return {phone.key for phone in list(self._phones) if phone.visible}

    # The relay

    def _run(self) -> None:
        with contextlib.suppress(asyncio.CancelledError):
            asyncio.run(self._stay_connected())
        self._store.set_status(state="off")

    async def _stay_connected(self) -> None:
        self._loop, self._main = asyncio.get_running_loop(), asyncio.current_task()
        self._ready.set()
        failures = 0
        while True:
            if failures == 0:
                self._store.set_status(state="connecting", relay=self._relay)
            since = time.monotonic()
            try:
                await self._wait_for_phones()
                problem = "the relay ended the connection"
            except RelayRefused as exc:
                problem = str(exc)
            except (OSError, socket_errors.WebSocketException, asyncio.TimeoutError, ValueError) as exc:
                problem = str(exc) or type(exc).__name__
            if time.monotonic() - since > 60:
                failures = 0
            logger.info("the relay is not connected: %s", problem)
            self._store.set_status(state="failed", problem=problem, relay=self._relay)
            await asyncio.sleep(self._retry[min(failures, len(self._retry) - 1)])
            failures += 1

    async def _wait_for_phones(self) -> None:
        identity = self._identity
        async with sockets.connect(f"{self._relay}/relay/computer/{identity.channel}", open_timeout=10, max_size=4096) as line:
            challenge = json.loads(await asyncio.wait_for(line.recv(), _HANDSHAKE_SECONDS))["challenge"]
            signature = identity.signer.sign(signed(identity.channel, challenge))
            await line.send(json.dumps({
                "key": encoded(identity.signing_public), "signature": encoded(signature), "password": self._password,
            }))
            try:
                await asyncio.wait_for(line.recv(), _HANDSHAKE_SECONDS)
            except socket_errors.ConnectionClosed as exc:
                raise RelayRefused((exc.rcvd.reason if exc.rcvd else "") or "the relay refused this computer") from exc
            self._store.set_status(state="connected", relay=self._relay)
            # Phones that are connected stay so when only this line has to be made anew.
            async for message in line:
                task = asyncio.create_task(self._answer(str(json.loads(message)["phone"])))
                self._calls.add(task)
                task.add_done_callback(self._calls.discard)

    # One phone

    async def _answer(self, ticket: str) -> None:
        try:
            async with sockets.connect(f"{self._relay}/relay/answer/{ticket}", open_timeout=10, max_size=MAX_MESSAGE) as line:
                await self._talk(line)
        except (OSError, socket_errors.WebSocketException, asyncio.TimeoutError, ValueError, KeyError) as exc:
            logger.info("a phone was disconnected: %s", exc or type(exc).__name__)
        except Exception:
            logger.exception("a phone could not be served")

    async def _talk(self, line: ClientConnection) -> None:
        handshake = Responder(self._identity.noise_key, PROTOCOL + self._identity.channel.encode())
        public, payload = handshake.read(await _received(line))
        asked, key = json.loads(payload), encoded(public)
        secret = str(asked.get("invitation") or "")
        known = self._store.device(key) is not None
        if not known and not (secret and self._store.invited(secret)):
            # Nothing here is told to a stranger but that.
            await line.send(handshake.answer(json.dumps({"refused": "expired" if secret else "unpaired"}).encode())[0])
            return
        answer, send, receive = handshake.answer(json.dumps({
            "computer": self._name, "version": self._version, "push_key": push.sender_key(self._identity.push_key),
        }).encode())
        await line.send(answer)
        # A copy of an old first message gets this far, but never past the next one.
        kind, _, _ = parse(receive.open(await _received(line)))
        if kind is not Kind.CONTROL:
            return
        name = str(asked.get("name") or "")
        if secret and self._store.invited(secret):
            self._store.redeem(secret, key, name)
        if (device := self._store.device(key)) is None:
            return
        phone = _Phone(key, device.name)
        self._phones.add(phone)
        self._store.seen(key)
        channel = _Channel(line, send, receive)
        try:
            await channel.send(Kind.CONTROL, 0, _json({"paired": device.name}))
            async with httpx.AsyncClient(
                base_url=self._console.url, trust_env=False, timeout=httpx.Timeout(300, connect=10),
                headers={"Origin": self._console.url, "Cookie": self._console.cookie},
            ) as client:
                watch = asyncio.create_task(self._watch(phone, line))
                phone.tasks.add(watch)
                async for message in line:
                    await self._take(phone, channel, client, channel.open(message))
        finally:
            self._phones.discard(phone)
            for task in phone.tasks:
                task.cancel()
            self._store.seen(key)

    async def _watch(self, phone: _Phone, line: ClientConnection) -> None:
        """A phone that is taken off the list is out at once."""
        while self._store.device(phone.key) is not None:
            await asyncio.sleep(_WATCH_SECONDS)
        await line.close(4403, "revoked")

    async def _take(self, phone: _Phone, channel: _Channel, client: httpx.AsyncClient, message: bytes) -> None:
        kind, number, body = parse(message)
        if kind is Kind.CONTROL:
            await self._control(phone, channel, json.loads(body))
        elif kind is Kind.OPEN:
            if number in phone.streams or len(phone.streams) >= _STREAMS:
                await channel.send(Kind.CLOSE, number, _json({"code": 1013}))
                return
            inbox: asyncio.Queue = asyncio.Queue(maxsize=64)
            task = asyncio.create_task(self._serve(phone, channel, client, number, json.loads(body), inbox))
            phone.streams[number] = _Stream(inbox, task)
            phone.tasks.add(task)
            task.add_done_callback(phone.tasks.discard)
        elif (stream := phone.streams.get(number)) is not None:
            if kind is Kind.CLOSE:
                stream.task.cancel()
                phone.streams.pop(number, None)
            else:
                await stream.inbox.put((kind, body))

    async def _control(self, phone: _Phone, channel: _Channel, asked: dict[str, Any]) -> None:
        if "ping" in asked:
            await channel.send(Kind.CONTROL, 0, _json({"pong": asked["ping"]}))
        if "visible" in asked:
            phone.visible = bool(asked["visible"])
        if "push" in asked and (asked["push"] is None or push.usable(asked["push"])):
            self._store.set_push(phone.key, asked["push"])
            await channel.send(Kind.CONTROL, 0, _json({"push": asked["push"] is not None}))
        if asked.get("leave"):
            self._store.remove(phone.key)
        if asked.get("move"):
            # The page put on the home screen has a storage of its own, and pairs again in place of this one.
            secret, expires = self._store.invite(instead_of=phone.key)
            await channel.send(Kind.CONTROL, 0, _json({"move": secret, "expires_at": expires}))

    async def _serve(
        self, phone: _Phone, channel: _Channel, client: httpx.AsyncClient, number: int, asked: dict[str, Any], inbox: asyncio.Queue,
    ) -> None:
        try:
            if "stream" in asked:
                await self._stream(channel, number, str(asked["stream"]), inbox)
            else:
                await _request(channel, client, number, asked, inbox)
        except (httpx.HTTPError, OSError, socket_errors.WebSocketException) as exc:
            logger.info("the console did not answer a phone: %s", exc or type(exc).__name__)
            with contextlib.suppress(socket_errors.WebSocketException):
                await channel.send(Kind.CLOSE, number, _json({"code": 1011}))
        finally:
            phone.streams.pop(number, None)
            while not inbox.empty():  # whoever waits to put more in goes on
                inbox.get_nowait()

    async def _stream(self, channel: _Channel, number: int, address: str, inbox: asyncio.Queue) -> None:
        if not remote_stream_allowed(address):
            await channel.send(Kind.CLOSE, number, _json({"code": 1008}))
            return
        code = 1000
        async with sockets.connect(
            socket_address(self._console.url) + address, origin=self._console.url, proxy=None, max_size=None,  # type: ignore[arg-type]
            additional_headers={"Cookie": self._console.cookie},
        ) as events:
            await channel.send(Kind.HEAD, number, _json({"status": 101}))
            sent = asyncio.create_task(_phone_events(events, inbox))
            try:
                async for event in events:
                    await channel.body(number, event.encode() if isinstance(event, str) else event)
                code = events.close_code or 1000
            except socket_errors.ConnectionClosed as exc:
                code = exc.rcvd.code if exc.rcvd else 1006
            finally:
                sent.cancel()
        await channel.send(Kind.CLOSE, number, _json({"code": code}))


async def _received(line: ClientConnection) -> bytes:
    message = await asyncio.wait_for(line.recv(), _HANDSHAKE_SECONDS)
    return _binary(message)


def _binary(message: str | bytes) -> bytes:
    if isinstance(message, bytes):
        return message
    raise ValueError("not a message of a phone")


async def _phone_events(events: ClientConnection, inbox: asyncio.Queue) -> None:
    """What the page says in the stream."""
    said = b""
    while True:
        kind, body = await inbox.get()
        said += body
        if kind is Kind.END:
            await events.send(said.decode())
            said = b""


async def _request(channel: _Channel, client: httpx.AsyncClient, number: int, asked: dict[str, Any], inbox: asyncio.Queue) -> None:
    method, address = str(asked.get("method") or "GET").upper(), str(asked.get("path") or "")
    if not remote_request_allowed(method, address):
        await channel.send(Kind.HEAD, number, _json({"status": 403, "headers": {"content-type": "application/json"}}))
        await channel.body(number, _json({"detail": {
            "code": "error.remote_not_allowed", "message": "this can only be done on the computer itself",
        }}))
        return

    async def content() -> AsyncIterator[bytes]:
        while True:
            kind, body = await inbox.get()
            if kind is Kind.DATA:
                yield body
            else:
                return

    has_body = method != "GET"
    async with client.stream(
        method, address, content=content() if has_body else None,
        headers={"Content-Type": str(asked["type"])} if has_body and asked.get("type") else None,
    ) as answer:
        headers = {name: answer.headers[name] for name in _HEADERS if name in answer.headers}
        await channel.send(Kind.HEAD, number, _json({"status": answer.status_code, "headers": headers}))
        async for part in answer.aiter_bytes(CHUNK):
            await channel.send(Kind.DATA, number, part)
    await channel.send(Kind.END, number)


class _Channel:
    """Seals in the order in which it sends."""

    def __init__(self, line: ClientConnection, send: Cipher, receive: Cipher) -> None:
        self._line, self._send, self._receive = line, send, receive
        self._turn = asyncio.Lock()

    def open(self, message: str | bytes) -> bytes:
        return self._receive.open(_binary(message))

    async def send(self, kind: Kind, stream: int, body: bytes = b"") -> None:
        async with self._turn:
            await self._line.send(self._send.seal(frame(kind, stream, body)))

    async def body(self, stream: int, content: bytes) -> None:
        for start in range(0, len(content), CHUNK):
            await self.send(Kind.DATA, stream, content[start:start + CHUNK])
        await self.send(Kind.END, stream)


def signed(channel: str, challenge: str) -> bytes:
    """What proves to the relay that a computer owns its channel."""
    return f"wright-relay/1 {channel} {challenge}".encode()


def _json(value: dict[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode()


__all__ = ["Console", "RemoteBridge", "signed", "socket_address"]
