"""The user's own browser, with their sign-ins, one website at a time.

A website is open to the agent while a rule of the user's allows it, or, when
they allowed it once, for as long as no other website was opened. Both are looked up at
every step, so taking a permission back holds from the next click on. The
engine asks ``permitted`` as well, for each message to the browser.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ...domain.gateway.browser import BrowserError, UserBrowserFactory
from ...domain.policy.permission.user_sites import site_of
from .session import page_origin

_OPEN_SECONDS, _SECONDS = 90.0, 45.0
_MAX_HIDDEN = 5

# What the user's rules say about a website in their browser: "allow", "deny", "ask" or nothing.
SiteRules = Callable[[str], str]


class UserBrowser:
    def __init__(self, engine_factory: UserBrowserFactory, rules: SiteRules) -> None:
        self._rules = rules
        self._engine = engine_factory(self.permitted)
        # The website that the last approval was about.
        self._once = ""
        self._front = ""
        self._closed = False

    def permitted(self, url: str) -> bool:
        site = site_of(url)
        if self._closed or not site:
            return False
        rule = self._rules(site)
        return rule == "allow" or (rule != "deny" and site == self._once)

    @property
    def front(self) -> str:
        return self._front

    def open(self, url: str, *, size: tuple[int, int] | None, cancelled: Callable[[], bool]) -> dict[str, Any]:
        site = site_of(url)
        if not site:
            page_origin(url)  # says what is wrong with it
        # The page in front led here and was held back until now. Loading it again could lose what it shows.
        waiting = self._engine.running and url == self._front and not self.permitted(url)
        # The call was authorized before it came here. What a rule allows ends with the rule, so it is not noted.
        self._once = "" if self._rules(site) == "allow" else site
        if waiting:
            return self._run("view", {}, cancelled, _SECONDS)
        self._front = ""
        arguments = {"url": url, **({"width": size[0], "height": size[1]} if size else {})}
        return self._run("open", arguments, cancelled, _OPEN_SECONDS)

    def request(self, operation: str, arguments: dict[str, Any], *, cancelled: Callable[[], bool]) -> dict[str, Any]:
        if self._front and self._held_back():
            raise BrowserError(self._elsewhere())
        return self._run(operation, arguments, cancelled, _SECONDS)

    def close(self) -> None:
        self._closed = True
        self._engine.close()

    def _run(self, operation: str, arguments: dict[str, Any], cancelled: Callable[[], bool], timeout: float) -> dict[str, Any]:
        if self._closed:
            raise BrowserError("The browser of this conversation is closed")
        answer = self._engine.request(operation, arguments, timeout=timeout, cancelled=cancelled)
        self._front = answer.pop("front", "")
        answer.pop("requested", None)
        hidden = answer.pop("hidden", [])
        if self._held_back():
            if operation not in {"open", "act"}:
                raise BrowserError(self._elsewhere())
            return {"url": self._front, "note": self._elsewhere()}
        if hidden:
            answer["hidden"] = hidden[:_MAX_HIDDEN]
            answer["hidden_note"] = "The page shows parts of these websites, which the user has not allowed, so they are left out here."
        return answer

    def _held_back(self) -> bool:
        return site_of(self._front) != "" and not self.permitted(self._front)

    def _elsewhere(self) -> str:
        return (
            f"The page in front is of a website the user has not allowed: {self._front}. To see and use it, call browser_open "
            "with exactly this address and browser=user; the page stays as it is, and the user is asked."
        )


__all__ = ["UserBrowser"]
