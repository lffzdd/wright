"""The user's own browser, reached through Wright's extension in it.

Playwright speaks the browser's debugging protocol to a ``Relay`` in this
process, and the relay passes it on to the extension. So the relay is where
every read, click and script goes through, and where the user's permission for
a website counts: a tab whose page is on a website they did not allow, or
no longer allow, answers nothing but what is needed to follow where it goes.
The same holds for a frame of another website inside an allowed page.

Cookies and stored sign-ins are never handed out, not even of allowed websites.
"""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Callable
from itertools import count
from typing import Any
from urllib.parse import urlsplit

from ...core.lazy_import import lazy_module
from ...domain.gateway.browser import BrowserError, SitePermission
from ...domain.gateway.session_links import Channel, LinkError
from ..ipc.unix import connect
from .engine import PlaywrightEngine, Way
from .extension_setup import ExtensionSetup, connections, shipped_version

websockets_server = lazy_module("websockets.sync.server")

NOT_CONNECTED = (
    "The user's own browser is not connected. Tell the user: open the browser that has Wright's extension; if none has it "
    "yet, run `wright browser setup` in a terminal and follow its steps, which takes a minute. "
    "Pages that need no sign-in open in your own browser, without browser=user."
)
STOPPED = (
    "The user stopped Wright in their browser. Do not try again; ask them first. "
    "They turn it on again with Wright's button in the browser's toolbar."
)
NOT_ALLOWED = "The user has not allowed this website"
_CONNECT_SECONDS = 5.0

# What a tab answers whatever page it shows: following it, not looking at it.
_ALWAYS = frozenset({
    "Page.enable", "Page.getFrameTree", "Page.setLifecycleEventsEnabled", "Page.createIsolatedWorld", "Page.stopLoading",
    "Page.getNavigationHistory", "Page.navigateToHistoryEntry", "Page.bringToFront", "Log.enable", "Runtime.enable",
    "Runtime.runIfWaitingForDebugger", "Runtime.releaseObject", "Network.enable", "Network.setCacheDisabled",
    "Target.setAutoAttach", "Target.detachFromTarget", "Emulation.setDeviceMetricsOverride", "Emulation.setEmulatedMedia",
    "Emulation.setTouchEmulationEnabled", "Emulation.setFocusEmulationEnabled", "Security.enable",
})
# What no page's tab answers: these reach past the page, or to what the user is signed in with.
_NEVER = ("Storage.", "Browser.", "IndexedDB.", "CacheStorage.", "SystemInfo.", "Tracing.", "Extensions.")
_NEVER_METHODS = frozenset({
    "Network.getCookies", "Network.getAllCookies", "Network.setCookie", "Network.setCookies", "Network.deleteCookies",
    "Network.clearBrowserCookies", "Network.clearBrowserCache",
})
# What a page says of its own accord.
_SPOKEN = frozenset({"Runtime.consoleAPICalled", "Runtime.exceptionThrown", "Log.entryAdded", "Page.javascriptDialogOpening"})
_EMPTY = frozenset({"", ":", "about:blank", "about:srcdoc"})


class Relay:
    """The browser as Playwright sees it: only the tabs that Wright opened."""

    def __init__(self, channel: Channel, permitted: SitePermission) -> None:
        self._channel = channel
        self._permitted = permitted
        self._secret = secrets.token_urlsafe(24)
        self._numbers = count(1)
        self._waiting: dict[int, Callable[[dict[str, Any]], None]] = {}
        # Address of the page of every session: a tab's own, "tab-7", and those of its frames.
        self._pages: dict[str, str] = {}
        self._tabs: dict[str, int] = {}
        # For the session of a frame: that frame, since frames inside it speak there as well.
        self._frames: dict[str, str] = {}
        self._targets: dict[str, dict[str, Any]] = {}
        self._playwright: Any = None
        self.stopped = False
        self.hidden: set[str] = set()
        self._server = websockets_server.serve(
            self._serve, "127.0.0.1", 0, process_request=self._check, max_size=None, compression=None,
        )
        port = self._server.socket.getsockname()[1]
        self.endpoint = f"ws://127.0.0.1:{port}/{self._secret}"
        threading.Thread(target=self._server.serve_forever, name="wright-user-browser", daemon=True).start()
        threading.Thread(target=self._read_browser, name="wright-user-browser-link", daemon=True).start()

    def close(self) -> None:
        self._channel.close()
        if self._playwright is not None:
            self._playwright.close()
        self._server.shutdown()

    def _check(self, connection: Any, request: Any) -> Any:
        # Any program of this computer can reach the port.
        if self._playwright is None and secrets.compare_digest(request.path, f"/{self._secret}"):
            return None
        return connection.respond(403, "")

    # The browser's side -------------------------------------------------------

    def _ask(self, method: str, params: dict[str, Any], then: Callable[[dict[str, Any]], None]) -> None:
        number = next(self._numbers)
        self._waiting[number] = then
        self._channel.send({"id": number, "method": method, "params": params})

    def _read_browser(self) -> None:
        try:
            while True:
                message = self._channel.receive()
                if "event" in message:
                    self._happened(message)
                elif then := self._waiting.pop(message.get("id", 0), None):
                    then(message)
        except LinkError:
            pass
        except websockets_server.ConnectionClosed:
            pass  # Playwright has gone
        finally:
            if self._playwright is not None:
                self._playwright.close()

    def _happened(self, message: dict[str, Any]) -> None:
        kind = message["event"]
        if kind == "stopped":
            self.stopped = True
            raise LinkError("stopped")
        own = f"tab-{message['tab']}"
        if kind == "opened":
            self._attached(own, message["tab"], message["target"])
        elif kind == "address" and own in self._pages:
            self._pages[own] = message["url"]
        elif kind == "closed" and own in self._tabs:
            self._forget(own)
        elif kind == "page" and own in self._tabs:
            session = message.get("session") or own
            method, params = message["method"], message.get("params") or {}
            self._follow(session, message["tab"], method, params)
            if method not in _SPOKEN or self._open(session):
                self._tell({"sessionId": session, "method": method, "params": params})

    def _follow(self, session: str, tab: int, method: str, params: dict[str, Any]) -> None:
        if method == "Page.frameNavigated":
            frame = params["frame"]
            # A frame of the same website is part of its page and has no session of its own.
            if frame["id"] == self._frames.get(session, frame["id"]) and (session in self._frames or not frame.get("parentId")):
                self._pages[session] = frame["url"]
        elif method == "Target.attachedToTarget":
            child = params["sessionId"]
            self._tabs[child] = tab
            self._pages[child] = params["targetInfo"].get("url", "")
            self._frames[child] = params["targetInfo"]["targetId"]
        elif method == "Target.detachedFromTarget":
            self._tabs.pop(params["sessionId"], None)
            self._pages.pop(params["sessionId"], None)
            self._frames.pop(params["sessionId"], None)

    def _open(self, session: str) -> bool:
        """Whether the page of a session may be read and used now."""
        address = self._pages.get(session)
        return address is not None and self._allows(address)

    def _allows(self, address: str) -> bool:
        return address in _EMPTY or address.startswith("chrome-error://") or self._permitted(address)

    # Playwright's side --------------------------------------------------------

    def _tell(self, message: dict[str, Any]) -> None:
        if self._playwright is not None:
            self._playwright.send(json.dumps(message))

    def _serve(self, connection: Any) -> None:
        self._playwright = connection
        try:
            for raw in connection:
                self._asked(json.loads(raw))
        except LinkError:
            pass

    def _asked(self, message: dict[str, Any]) -> None:
        method, params, session = message["method"], message.get("params") or {}, message.get("sessionId")
        about = {"id": message["id"], **({"sessionId": session} if session else {})}

        def refuse(reason: str) -> None:
            self._tell({**about, "error": {"code": -32000, "message": reason}})

        def answer(result: dict[str, Any]) -> None:
            if "error" in result:
                refuse(str(result["error"]))
            else:
                self._tell({**about, "result": result.get("result") or {}})

        if method == "Wright.allowed":
            answer({"result": {"allowed": self._allows(params["url"])}})
            return
        if session is None or session == "browser":
            self._asked_of_browser(method, params, answer)
            return
        if session not in self._tabs:
            refuse("The tab is closed")
            return
        if reason := self._refusal(session, method, params):
            if method in {"Runtime.evaluate", "Runtime.callFunctionOn"}:
                # As if the page had thrown it. Playwright takes any other failure for a page that is loading, and tries again.
                thrown = {"type": "string", "value": reason}
                details = {"exceptionId": 0, "text": reason, "lineNumber": 0, "columnNumber": 0, "exception": thrown}
                answer({"result": {"result": thrown, "exceptionDetails": details}})
            else:
                refuse(reason)
            return
        tab = self._tabs[session]
        if method == "Page.close":
            self._ask("close", {"tab": tab}, answer)
            return
        own = session == f"tab-{tab}"
        self._ask("command", {"tab": tab, "method": method, "params": params, **({} if own else {"session": session})}, answer)

    def _refusal(self, session: str, method: str, params: dict[str, Any]) -> str:
        if method.startswith(_NEVER) or method in _NEVER_METHODS:
            return f"{method} is not available in the user's browser"
        if method == "Page.navigate":
            address = params.get("url", "")
            return "" if self._allows(address) else NOT_ALLOWED
        if method == "Page.addScriptToEvaluateOnNewDocument":
            # It would run in whatever page comes next.
            return "A script for later pages is not available in the user's browser" if params.get("source") else ""
        if method in _ALWAYS or self._open(session):
            return ""
        if host := urlsplit(self._pages.get(session, "")).hostname:
            self.hidden.add(host)
        return NOT_ALLOWED

    def _asked_of_browser(self, method: str, params: dict[str, Any], answer: Callable[[dict[str, Any]], None]) -> None:
        if method == "Browser.getVersion":
            answer({"result": {"protocolVersion": "1.3", "product": "Chrome/125", "revision": "", "userAgent": "", "jsVersion": ""}})
        elif method in {"Target.setAutoAttach", "Browser.setDownloadBehavior"}:
            answer({})
        elif method == "Target.attachToBrowserTarget":
            answer({"result": {"sessionId": "browser"}})
        elif method == "Target.getTargetInfo":
            answer({"result": {"targetInfo": {"targetId": "browser", "type": "browser", "title": "", "url": "", "attached": True}}})
        elif method == "Target.createTarget":
            def opened(message: dict[str, Any]) -> None:
                if "error" not in message:
                    found = message["result"]
                    self._attached(f"tab-{found['tab']}", found["tab"], found["target"])
                    message = {"result": {"targetId": found["target"]["targetId"]}}
                answer(message)
            self._ask("open", {}, opened)
        elif method in {"Target.closeTarget", "Target.activateTarget"}:
            session = next((name for name, target in self._targets.items() if target["targetId"] == params.get("targetId")), "")
            if method == "Target.closeTarget" and session:
                self._ask("close", {"tab": self._tabs[session]}, lambda _message: answer({"result": {"success": True}}))
            else:
                answer({})
        else:
            answer({"error": f"{method} is not available in the user's browser"})

    def _attached(self, session: str, tab: int, target: dict[str, Any]) -> None:
        self._tabs[session] = tab
        self._targets[session] = target
        self._pages[session] = target.get("url", "")
        self._tell({"method": "Target.attachedToTarget", "params": {
            "sessionId": session, "waitingForDebugger": False,
            "targetInfo": {**target, "type": "page", "attached": True, "browserContextId": "user"},
        }})

    def _forget(self, session: str) -> None:
        tab = self._tabs[session]
        for name in [name for name, owner in self._tabs.items() if owner == tab]:
            del self._tabs[name]
            self._pages.pop(name, None)
            self._frames.pop(name, None)
        target = self._targets.pop(session, {})
        self._tell({"method": "Target.detachedFromTarget", "params": {"sessionId": session, "targetId": target.get("targetId", "")}})


class UserBrowserEngine(PlaywrightEngine):
    """The browser the user works in, with their sign-ins, as far as they allow it."""

    def __init__(self, permitted: SitePermission, *, setup: Callable[[], ExtensionSetup] = ExtensionSetup, **options: Any) -> None:
        super().__init__(None, **options)  # type: ignore[arg-type]  # it needs no proxy of ours
        self._permitted = permitted
        self._setup = setup

    def request(
        self, operation: str, arguments: dict[str, Any], *, timeout: float, cancelled: Callable[[], bool],
    ) -> dict[str, Any]:
        relay = self._way if isinstance(self._way, Relay) else None
        if relay is not None:
            relay.hidden.clear()
        try:
            answer = super().request(operation, arguments, timeout=timeout, cancelled=cancelled)
        except BrowserError:
            relay = self._way if isinstance(self._way, Relay) else relay
            if relay is not None and relay.stopped:
                self.close()
                raise BrowserError(STOPPED) from None
            raise
        relay = self._way if isinstance(self._way, Relay) else relay
        if relay is not None and relay.hidden:
            answer["hidden"] = sorted(relay.hidden)
        return answer

    def _way_out(self) -> tuple[Way, str]:
        relay = Relay(self._reach(), self._permitted)
        return relay, relay.endpoint

    def _reach(self) -> Channel:
        for found in connections():
            try:
                channel = connect(found["address"], timeout=_CONNECT_SECONDS)
            except LinkError:
                continue
            try:
                channel.send({"id": 0, "method": "hello"})
                answer = channel.receive(_CONNECT_SECONDS)
                if answer.get("error") == "PAUSED":
                    raise BrowserError(STOPPED)
                if _older(found.get("version", ""), shipped_version()):
                    self._renew(channel)
                    raise BrowserError("Wright's extension in the user's browser has just been brought up to date. Try again now.")
                return channel
            except LinkError:
                channel.close()
            except BrowserError:
                channel.close()
                raise
        raise BrowserError(NOT_CONNECTED)

    def _renew(self, channel: Channel) -> None:
        """The extension loads its files again from Wright's folder."""
        self._setup().refresh()
        channel.send({"id": 0, "method": "reload"})
        channel.receive(_CONNECT_SECONDS)


def _older(version: str, than: str) -> bool:
    def parts(text: str) -> tuple[int, ...]:
        return tuple(int(part) for part in text.split(".") if part.isdigit())
    return parts(version) < parts(than)


__all__ = ["NOT_CONNECTED", "STOPPED", "Relay", "UserBrowserEngine"]
