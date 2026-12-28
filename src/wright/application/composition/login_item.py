"""Whether Wright starts in the background when the person logs in."""

from __future__ import annotations

from ...infrastructure.runtime.login_item import LoginItem


def login_item() -> LoginItem:
    return LoginItem()


__all__ = ["login_item"]
