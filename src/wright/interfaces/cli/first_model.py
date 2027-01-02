"""Ask for a provider, its key and a model when a terminal session starts without a model."""

from __future__ import annotations

import os
import signal
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from ...application.composition.settings import (
    chatgpt_service,
    load_settings,
    model_directory,
    secrets_service,
    settings_service,
)
from ...application.session.directory import SessionDirectoryError
from ...core.lazy_import import lazy_module
from ...domain.gateway.chatgpt import ChatGPTAuthError
from ...domain.model.llm.providers import ListedModels, ProviderSpec
from ...domain.model.settings import SettingsError
from ..i18n import t

prompt_toolkit = lazy_module("prompt_toolkit")
shortcuts = lazy_module("prompt_toolkit.shortcuts")

_SHOWN_MODELS = 8
_SIGN_IN_SECONDS = 180
_Opened = TypeVar("_Opened")


def open_with_model(open_session: Callable[[], _Opened], workspace: Path) -> _Opened:
    """Open the session; without a model, ask for one at the terminal and open it then."""
    try:
        return open_session()
    except SessionDirectoryError as exc:
        if exc.kind != "no_model" or not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise
        try:
            chosen = choose_first_model(workspace)
        except (KeyboardInterrupt, EOFError):
            chosen = False
        if not chosen:
            raise
    return open_session()


def choose_first_model(workspace: Path) -> bool:
    """Make one model the default, connecting a provider first if none is; False when the person stops."""
    print(t("cli.first.title"))
    models = model_directory().choices(load_settings(workspace).llm)
    while not models:
        try:
            _connect()
        except _Elsewhere:
            return False
        models = model_directory().choices(load_settings(workspace).llm)
    model = shortcuts.choice(t("cli.first.choose_model"), options=[(name, name) for name in models[:_SHOWN_MODELS]])
    settings_service(workspace).update("user", "llm.model", model)
    print(t("cli.first.saved", model=model) + "\n")
    return True


def connect_provider(model: str = "") -> str:
    """``/connect``: ask for a provider and its key in a running session, starting at the one of ``model``.

    Returns what to say afterwards.
    """
    try:
        connected = None
        while connected is None:
            connected = _connect(model.partition("/")[0])
    except _Elsewhere:
        return t("cli.connect.elsewhere")
    except (KeyboardInterrupt, EOFError):
        return ""
    return t("cli.connect.done", name=connected.name)


def connect_provider_beside_a_loop(model: str = "") -> str:
    """The same from the main thread of an interface with an event loop, where no other prompt can run.

    Ctrl+C during the questions is one of their keys. While the browser is
    awaited it is a signal, which must not end the interface.
    """
    said: list[str] = []
    asking = threading.Thread(target=lambda: said.append(connect_provider(model)), daemon=True, name="connect-provider")
    left = threading.Event()
    before = signal.signal(signal.SIGINT, lambda *_: left.set())
    try:
        asking.start()
        while asking.is_alive() and not left.is_set():
            asking.join(0.1)
    finally:
        signal.signal(signal.SIGINT, before)
    return said[0] if said else ""


class _Elsewhere(Exception):
    """What the person wants to connect needs more than a key."""


def _connect(suggested: str = "") -> ProviderSpec | None:
    """One try at connecting a provider; None when it did not work out."""
    providers = [item for item in model_directory().registry().providers if item.enabled and item.key_env and item.base_url]
    options: list[tuple[tuple[str, ProviderSpec | None], str]] = []
    for provider in providers:
        if provider.sign_in:
            options.append((("sign_in", provider), t("cli.first.sign_in")))
        options.append((("key", provider), t("cli.first.provider", name=provider.name)))
    options.append((("other", None), t("cli.first.other")))
    first = next((value for value, _ in options if value[1] is not None and value[1].id == suggested), options[0][0])
    how, provider = shortcuts.choice(t("cli.first.choose_provider"), options=options, default=first)
    if provider is None:
        raise _Elsewhere
    try:
        if how == "key":
            return provider if _ask_key(provider) else None
        print(t("cli.chatgpt.consent"))
        chatgpt_service().login_loopback(
            timeout=_SIGN_IN_SECONDS, on_url=lambda url: print(t("cli.chatgpt.url", url=url), flush=True),
        )
    except (ChatGPTAuthError, SettingsError) as exc:
        print(t("cli.first.failed", detail=exc))
        return None
    if error := _listed(provider).error:
        print(t("cli.first.failed", detail=error))
    return provider


def _ask_key(provider: ProviderSpec) -> bool:
    """Ask until the provider takes a key; an empty line goes back to the list."""
    before = os.environ.get(provider.key_env)
    while key := prompt_toolkit.prompt(t("cli.first.key", name=provider.name), is_password=True).strip():
        secrets_service().set(provider.key_env, key)
        listed = _listed(provider)
        if not listed.refused:
            if listed.error:
                # Not reachable now; the key may still be right, and the known models can be chosen.
                print(t("cli.first.failed", detail=listed.error))
            return True
        secrets_service().set(provider.key_env, before)
        print(t("cli.first.refused", name=provider.name))
    return False


def _listed(provider: ProviderSpec) -> ListedModels:
    print(t("cli.first.checking", name=provider.name))
    return model_directory().refresh(provider.id, refresh_metadata=False)


__all__ = ["choose_first_model", "connect_provider", "connect_provider_beside_a_loop", "open_with_model"]
