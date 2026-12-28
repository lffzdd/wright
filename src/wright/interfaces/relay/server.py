"""Joins a phone and a computer that both call here, and serves the page the phone opens.

A computer waits on ``/relay/computer/CHANNEL``. When a phone comes to ``/relay/phone/CHANNEL`` it is told a ticket,
and calls back on ``/relay/answer/TICKET``; from there on the two talk with each other. What they say is encrypted
between them. Their names are not known here, only the channel, the addresses they call from, and how much they say.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

CHANNEL = re.compile(r"[A-Za-z0-9_-]{22}")
_ANSWER_SECONDS = 15.0
_PHONES = 16
_COMPUTERS = 1000
# Told to whoever is turned away.
OFFLINE, REFUSED, REPLACED, FULL = 4404, 4401, 4409, 4429


@dataclass
class _Computer:
    line: WebSocket
    phones: int = 0
    gone: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class _Call:
    computer: asyncio.Future[WebSocket]
    done: asyncio.Event = field(default_factory=asyncio.Event)


def _decoded(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def proven(channel: str, challenge: str, said: object) -> bool:
    """Whether this is the computer the channel is named after."""
    try:
        assert isinstance(said, dict)
        key = _decoded(said["key"])
        if base64.urlsafe_b64encode(hashlib.sha256(key).digest()[:16]).rstrip(b"=").decode() != channel:
            return False
        Ed25519PublicKey.from_public_bytes(key).verify(
            _decoded(said["signature"]), f"wright-relay/1 {channel} {challenge}".encode(),
        )
    except (AssertionError, InvalidSignature, KeyError, TypeError, ValueError, binascii.Error):
        return False
    return True


def create_relay(static: Path, *, password: str = "") -> FastAPI:
    app = FastAPI(title="Wright relay", docs_url=None, redoc_url=None, openapi_url=None)
    computers: dict[str, _Computer] = {}
    calls: dict[str, _Call] = {}

    @app.websocket("/relay/computer/{channel}")
    async def computer(line: WebSocket, channel: str) -> None:
        await line.accept()
        challenge = secrets.token_urlsafe(24)
        await line.send_text(json.dumps({"challenge": challenge}))
        try:
            said = json.loads(await asyncio.wait_for(line.receive_text(), _ANSWER_SECONDS))
        except (TimeoutError, asyncio.TimeoutError, ValueError, KeyError, WebSocketDisconnect):
            return
        if not proven(channel, challenge, said):
            await line.close(REFUSED, "the key does not belong to this channel")
            return
        if password and not hmac.compare_digest(str(said.get("password") or "").encode(), password.encode()):
            await line.close(REFUSED, "the relay password is wrong")
            return
        if channel not in computers and len(computers) >= _COMPUTERS:
            await line.close(FULL, "the relay is full")
            return
        before, here = computers.get(channel), _Computer(line)
        computers[channel] = here
        if before is not None:
            before.gone.set()
        await line.send_text(json.dumps({"ready": True}))
        leaving = asyncio.create_task(_until_closed(line))
        replaced = asyncio.create_task(here.gone.wait())
        await asyncio.wait({leaving, replaced}, return_when=asyncio.FIRST_COMPLETED)
        leaving.cancel()
        replaced.cancel()
        if computers.get(channel) is here:
            del computers[channel]
        elif here.gone.is_set():
            await _close(line, REPLACED, "another Wright of this computer took over")

    @app.websocket("/relay/phone/{channel}")
    async def phone(line: WebSocket, channel: str) -> None:
        if not _own_page(line):
            await line.close(1008)
            return
        await line.accept()
        waiting = computers.get(channel)
        if waiting is None:
            await line.close(OFFLINE, "offline")
            return
        if waiting.phones >= _PHONES:
            await line.close(FULL, "full")
            return
        waiting.phones += 1
        ticket, call = secrets.token_urlsafe(24), _Call(asyncio.get_running_loop().create_future())
        calls[ticket] = call
        try:
            await waiting.line.send_text(json.dumps({"phone": ticket}))
            answered = await asyncio.wait_for(call.computer, _ANSWER_SECONDS)
            await _join(line, answered)
        except (TimeoutError, asyncio.TimeoutError, RuntimeError, WebSocketDisconnect):
            await _close(line, OFFLINE, "offline")
        finally:
            calls.pop(ticket, None)
            call.done.set()
            waiting.phones -= 1

    @app.websocket("/relay/answer/{ticket}")
    async def answer(line: WebSocket, ticket: str) -> None:
        call = calls.pop(ticket, None)
        if call is None or call.computer.done():
            await line.close(1008)
            return
        await line.accept()
        call.computer.set_result(line)
        await call.done.wait()

    _serve_page(app, static)
    return app


def _own_page(line: WebSocket) -> bool:
    """Not another website in the phone's browser. It could say nothing useful, but has no business here."""
    origin = line.headers.get("origin", "")
    return origin.split("://", 1)[-1] == line.headers.get("host", "")


async def _until_closed(line: WebSocket) -> None:
    try:
        while True:
            await line.receive_bytes()
    except (WebSocketDisconnect, RuntimeError, KeyError):
        pass


async def _join(phone: WebSocket, computer: WebSocket) -> None:
    """Pass everything on until one of them ends, and tell the other how."""
    ways = [asyncio.create_task(_pass_on(phone, computer)), asyncio.create_task(_pass_on(computer, phone))]
    done, left = await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
    for task in left:
        task.cancel()
    code, reason = next(iter(done)).result()
    await _close(phone, code, reason)
    await _close(computer, code, reason)


async def _pass_on(source: WebSocket, target: WebSocket) -> tuple[int, str]:
    """Waits for the target to take each message, so a slow phone slows the computer down and fills nothing here."""
    try:
        while True:
            await target.send_bytes(await source.receive_bytes())
    except WebSocketDisconnect as exc:
        return (exc.code if exc.code in {1000, 1001} or 4000 <= exc.code < 5000 else 1001), exc.reason or ""
    except (RuntimeError, KeyError):  # it is closed already, or sent text
        return 1001, ""


async def _close(line: WebSocket, code: int, reason: str) -> None:
    try:
        await line.close(code, reason)
    except (RuntimeError, WebSocketDisconnect):
        pass  # it was the one that left


def _serve_page(app: FastAPI, static: Path) -> None:
    @app.middleware("http")
    async def headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/c/{channel}/")
    def page(channel: str) -> Response:
        _known_shape(channel)
        return FileResponse(static / "phone.html")

    @app.get("/c/{channel}/app.webmanifest")
    def manifest(channel: str) -> Response:
        """Without a start address: an icon on the home screen then opens the page as it was when it was added."""
        _known_shape(channel)
        return JSONResponse({
            "name": "Wright", "short_name": "Wright", "display": "standalone", "scope": f"/c/{channel}/", "id": f"/c/{channel}/",
            "background_color": "#ffffff", "theme_color": "#ffffff",
            "icons": [{"src": f"/phone/icon-{size}.png", "sizes": f"{size}x{size}", "type": "image/png"} for size in (192, 512)],
        }, media_type="application/manifest+json")

    @app.get("/c/{channel}/worker.js")
    def worker(channel: str) -> Response:
        _known_shape(channel)
        return FileResponse(static / "phone" / "worker.js", media_type="text/javascript")

    for name in ("assets", "phone"):
        if (static / name).is_dir():
            app.mount(f"/{name}", StaticFiles(directory=static / name))


def _known_shape(channel: str) -> None:
    if not CHANNEL.fullmatch(channel):
        raise HTTPException(404)


__all__ = ["CHANNEL", "OFFLINE", "create_relay", "proven"]
