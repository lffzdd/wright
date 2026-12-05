"""The Web console's interactive terminals: REST to manage them, a WebSocket per terminal.

Socket frames are JSON. The browser sends ``{"type": "input", "data"}`` and
``{"type": "resize", "cols", "rows"}``; the server sends one
``{"type": "output", "data"}`` with recent output on connect, more ``output``
as it arrives, ``{"type": "busy", "busy"}`` whenever a command starts or
finishes (the terminal list has the current state), and ``{"type": "exit", "code"}`` when the shell ends.
"""

from __future__ import annotations

import asyncio
import json
import queue
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ...application.command.user_terminals import TerminalError, UserTerminals
from .auth import BootstrapAuth
from .websocket import websocket_allowed

_POLL_SECONDS = 0.25


class OpenTerminalBody(BaseModel):
    cols: int = 80
    rows: int = 24
    title: str = ""


class RenameTerminalBody(BaseModel):
    title: str


def create_terminal_router(
    terminals: UserTerminals,
    require: Callable[[Request], None],
    project_root: Callable[[str], Path],
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/workspaces/{registered_id}/terminals")
    def list_terminals(registered_id: str, request: Request) -> dict[str, Any]:
        require(request)
        reason = terminals.unavailable_reason()
        rows = [] if reason else terminals.list(project_root(registered_id))
        return {"available": reason is None, "reason": reason, "terminals": rows}

    @router.post("/workspaces/{registered_id}/terminals")
    def open_terminal(registered_id: str, body: OpenTerminalBody, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return terminals.open(project_root(registered_id), cols=body.cols, rows=body.rows, title=body.title)
        except TerminalError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.patch("/terminals/{terminal_id}")
    def rename_terminal(terminal_id: str, body: RenameTerminalBody, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return terminals.rename(terminal_id, body.title)
        except TerminalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/terminals/{terminal_id}")
    def close_terminal(terminal_id: str, request: Request) -> dict[str, Any]:
        require(request)
        try:
            terminals.close(terminal_id)
        except TerminalError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"terminal_id": terminal_id, "closed": True}

    return router


async def handle_terminal_stream(
    websocket: WebSocket, terminal_id: str, terminals: UserTerminals, auth: BootstrapAuth,
) -> None:
    if not websocket_allowed(websocket, auth):
        await websocket.close(code=1008)
        return
    try:
        backlog, inbox = terminals.attach(terminal_id)
    except TerminalError:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        if backlog:
            await websocket.send_json({"type": "output", "data": backlog})

        async def send_output() -> None:
            while True:
                try:
                    kind, value = await asyncio.to_thread(inbox.get, True, _POLL_SECONDS)
                except queue.Empty:
                    continue
                if kind == "exit":
                    await websocket.send_json({"type": "exit", "code": value})
                    return
                if kind == "busy":
                    await websocket.send_json({"type": "busy", "busy": value})
                    continue
                await websocket.send_json({"type": "output", "data": value})

        async def receive_input() -> None:
            while True:
                frame = _frame(await websocket.receive_text())
                try:
                    if frame.get("type") == "input" and isinstance(frame.get("data"), str):
                        terminals.write(terminal_id, frame["data"])
                    elif frame.get("type") == "resize":
                        terminals.resize(terminal_id, int(frame.get("cols", 80)), int(frame.get("rows", 24)))
                except (TerminalError, OSError, TypeError, ValueError):
                    # A closed terminal or a malformed size; the exit frame tells the page.
                    continue

        sender = asyncio.create_task(send_output())
        receiver = asyncio.create_task(receive_input())
        done, pending = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        for task in done:
            task.result()
    except WebSocketDisconnect:
        pass
    finally:
        terminals.detach(terminal_id, inbox)


def _frame(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}
