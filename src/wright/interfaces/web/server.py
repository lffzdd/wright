"""FastAPI surface and launcher for Wright's local Web console."""

from __future__ import annotations

import signal
import socket
import sys
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ...application.command.user_terminals import UserTerminals
from ...application.composition.remote import RemoteHost
from ...application.composition.settings import (
    chatgpt_service,
    load_settings,
    model_directory,
)
from ...application.composition.terminals import user_terminals
from ...application.session.directory import SessionDirectoryError
from ...application.session.sharing import release_name
from ...core.true_paths import resolved
from ...domain.gateway.chatgpt import ChatGPTAuthError
from ...domain.model.chatgpt import CALLBACK_PATH
from ...domain.model.workspace.worktree import WorktreeError
from ..background.console import ConsoleKeeper
from ..background.desktop_line import DesktopLine
from ..background.home import TerminalHome
from ..background.join import running_console
from ..background.resident import keep_schedules
from ..cli.startup import open_error_text
from ..first_message import FirstMessage, first_message
from ..i18n import error_text, t
from .auth import BootstrapAuth
from .desktop_routes import create_desktop_router
from .errors import error_detail
from .local_page import FRAME_SOURCES, create_local_page_router
from .page_proxy import PageProxies
from .phone_notices import PhoneNotices
from .reminders import create_reminder_router, reminder_notices
from .routes import create_api_router
from .runtime_manager import RuntimeManager, RuntimeManagerError
from .terminal_routes import create_terminal_router, handle_terminal_stream
from .websocket import handle_session_stream
from .workspace_routes import resolve_project_root


def _origin_for(request: Request) -> str:
    return f"{request.url.scheme}://{request.headers.get('host', '')}"


def default_static_dir() -> Path:
    """Directory Vite writes and this process serves."""

    return Path(__file__).resolve().parent / "static"


def create_app(
    manager: RuntimeManager,
    auth: BootstrapAuth,
    *,
    static_dir: Path | None = None,
    terminals: UserTerminals | None = None,
) -> FastAPI:
    terminals = terminals or user_terminals()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        pages.close()
        terminals.shutdown()
        manager.shutdown()

    app = FastAPI(title="Wright Local Web", docs_url=None, redoc_url=None, lifespan=lifespan)
    assets = (static_dir or default_static_dir()).resolve()
    pages = PageProxies(assets / "page" / "picker.js")

    @app.middleware("http")
    async def local_security(request: Request, call_next):
        host = request.url.hostname
        if host not in {"127.0.0.1", "localhost", "testserver"}:
            return Response("invalid host", status_code=400)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if origin != _origin_for(request):
                return Response("invalid origin", status_code=403)
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data: blob:; connect-src 'self' ws://127.0.0.1:* ws://localhost:*; "
            f"frame-src 'self' {FRAME_SOURCES}; "
            "font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        ))
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(RuntimeManagerError)
    def session_error(_request: Request, exc: RuntimeManagerError) -> JSONResponse:
        """Reaching the process that runs a session may fail in any route."""
        return JSONResponse({"detail": error_detail(exc)}, status_code=exc.status_code or 409)

    app.include_router(create_api_router(manager, auth))

    def require(request: Request) -> None:
        if not auth.valid(request.cookies.get(auth.cookie_name)):
            raise HTTPException(status_code=401, detail="authentication required")

    app.include_router(create_terminal_router(
        terminals, require, lambda registered_id: resolve_project_root(manager, registered_id)))

    app.include_router(create_local_page_router(require, pages))
    app.include_router(create_desktop_router(require, reminders=lambda: reminder_notices(manager, "desktop")))
    app.include_router(create_reminder_router(manager, require))

    @app.get(CALLBACK_PATH)
    def chatgpt_callback(request: Request) -> HTMLResponse:
        params = dict(request.query_params)
        error = bool(params.get("error"))
        try:
            chatgpt_service().finish_login(params)
        except ChatGPTAuthError:
            error = True
        if not error:
            # The sign-in may unlock OpenAI; fetch its models while the tab is open.
            try:
                model_directory().refresh("openai")
            except ValueError:
                pass
        message = (
            "Sign-in did not finish. You can close this window."
            if error
            else "Signed in with ChatGPT. You can close this window."
        )
        return HTMLResponse(
            f"<!doctype html><meta charset=utf-8><title>Wright</title><p>{message}</p>"
        )

    @app.websocket("/api/v1/sessions/{session_id}/stream")
    async def stream(websocket: WebSocket, session_id: str) -> None:
        await handle_session_stream(websocket, session_id, manager, auth)

    @app.websocket("/api/v1/terminals/{terminal_id}/stream")
    async def terminal_stream(websocket: WebSocket, terminal_id: str) -> None:
        await handle_terminal_stream(websocket, terminal_id, terminals, auth)

    if assets.is_dir():
        asset_dir = assets / "assets"
        if asset_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=asset_dir), name="assets")

        @app.get("/{path:path}")
        def frontend(path: str) -> FileResponse:
            def index_response() -> FileResponse:
                # The HTML shell points at content-hashed assets. Revalidate the
                # shell on each navigation so rebuilds cannot leave browsers on
                # an old UI.
                return FileResponse(
                    assets / "index.html",
                    headers={"Cache-Control": "no-cache, must-revalidate"},
                )

            requested = (assets / path).resolve()
            try:
                requested.relative_to(assets)
            except ValueError:
                requested = assets / "index.html"
            if path and requested.is_file():
                if requested.name == "index.html":
                    return index_response()
                return FileResponse(requested)
            return index_response()

    return app


def _listen(port: int) -> socket.socket:
    """A socket that accepts connections from now on.

    The URL is printed and opened before uvicorn has started. Browsers that
    connect in between wait in the backlog instead of being refused.
    """
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform != "win32":
            # On Windows this option would let two processes share the port.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(128)
    except OSError as exc:
        listener.close()
        raise SystemExit(f"cannot listen on 127.0.0.1:{port}: {exc.strerror or exc}") from exc
    return listener


def _session_to_show(manager: RuntimeManager, args: Any, first: FirstMessage | None) -> str:
    """Open the session the command line asks for, and send its task; empty when it asks for none."""
    resume = getattr(args, "resume", None) or None
    if first is None and not resume and not getattr(args, "continue_latest", False):
        return ""
    handle = manager.create(
        environment=args.environment, model=args.model, resume=resume, continue_latest=args.continue_latest,
    )
    if first is not None:
        images = [str(handle.upload_attachment(*image)["id"]) for image in first.images]
        documents = [str(handle.upload_document(*document)["id"]) for document in first.documents]
        handle.submit(first.text, uuid4().hex, images, documents, [])
    return str(handle.session_id)


def _start_failure(exc: Exception, project_root: Path) -> str:
    cause = exc.__cause__
    return open_error_text(cause, project_root) if isinstance(cause, SessionDirectoryError) else error_text(exc)


def run_web(args: Any) -> None:
    import uvicorn

    from ...application.composition.model_sdk import preload_model_sdk
    from ...application.composition.runtime import load_env

    project_root = resolved(args.workspace or Path.cwd())
    load_env(project_root)
    home = TerminalHome(getattr(args, "launcher", None))
    keep = load_settings(project_root).session.keep_running and not args.no_session_persistence
    desktop = getattr(args, "desktop", False)
    if keep and (home.can_leave or desktop) and (url := running_console(args, project_root)):
        print(f"Wright Web: {url}\n{t('background.console_joined')}", flush=True)
        if not args.no_open:
            webbrowser.open(url)
        return
    first = first_message(args)
    listener = _listen(args.web_port)
    manager = RuntimeManager(
        project_root,
        capacity=args.web_capacity,
        base_args=args,
    )
    auth = BootstrapAuth(port=listener.getsockname()[1])
    terminals = user_terminals()
    server = uvicorn.Server(uvicorn.Config(
        create_app(manager, auth, terminals=terminals),
        # Request access lines would bury the URL and real warnings.
        log_level="warning",
    ))
    url = f"http://127.0.0.1:{listener.getsockname()[1]}/#bootstrap={auth.bootstrap_token}"
    try:
        if session_id := _session_to_show(manager, args, first):
            url += f"&session={session_id}"
    except (RuntimeManagerError, WorktreeError) as exc:
        manager.shutdown()
        listener.close()
        raise SystemExit(_start_failure(exc, project_root)) from exc
    print(f"Wright Web: {url}", flush=True)
    preload_model_sdk(project_root, model=args.model, transport=args.transport)
    manager.run_schedules()
    if not args.no_open:
        webbrowser.open(url)

    def end() -> None:
        server.should_exit = True

    keeper = ConsoleKeeper(
        manager, project_root, f"http://127.0.0.1:{listener.getsockname()[1]}/#bootstrap={auth.bootstrap_token}",
        in_use=lambda: bool(server.server_state.connections) or terminals.any_open(), end=end,
    )

    noticed = PhoneNotices()
    phones = RemoteHost(
        f"http://127.0.0.1:{listener.getsockname()[1]}", f"{auth.cookie_name}={auth.exchange(auth.bootstrap_token)}",
        version=release_name(), look=lambda: [*noticed.look(), *reminder_notices(manager, "phone")],
    )
    phones.start()

    def lose_terminal() -> None:
        home.unwound()
        keeper.begin()

    if keeper.resident:
        keeper.begin()
    elif keep and home.can_leave:
        print(t("background.console_hint"), flush=True)
        home.on_lost = lose_terminal
        home.watch()
    if desktop:
        DesktopLine(end=end, leave=lambda: (home.leave(), keeper.begin())).start()
    if hasattr(signal, "SIGTERM"):
        # uvicorn ends on it, then sends it again; what follows here has to run.
        signal.signal(signal.SIGTERM, lambda *_: None)
    try:
        server.run(sockets=[listener])
    except KeyboardInterrupt:
        # uvicorn has shut down cleanly and re-raised the signal it caught.
        pass
    phones.close()
    keeper.close()
    if keep and (home.can_leave or desktop) and not home.lost and manager.has_schedules() and keep_schedules(project_root):
        if not desktop:
            print(t("background.schedules"))
