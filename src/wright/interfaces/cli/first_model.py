"""Ask for a provider, its key and a model when a terminal session starts without a model."""

from __future__ import annotations

import sys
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
        if not _connect():
            return False
        models = model_directory().choices(load_settings(workspace).llm)
    model = shortcuts.choice(t("cli.first.choose_model"), options=[(name, name) for name in models[:_SHOWN_MODELS]])
    settings_service(workspace).update("user", "llm.model", model)
    print(t("cli.first.saved", model=model) + "\n")
    return True


def _connect() -> bool:
    """One try at connecting a provider; False when it has to be done elsewhere."""
    providers = [item for item in model_directory().registry().providers if item.enabled and item.key_env and item.base_url]
    options: list[tuple[tuple[str, ProviderSpec | None], str]] = []
    for provider in providers:
        if provider.sign_in:
            options.append((("sign_in", provider), t("cli.first.sign_in")))
        options.append((("key", provider), t("cli.first.provider", name=provider.name)))
    options.append((("other", None), t("cli.first.other")))
    how, provider = shortcuts.choice(t("cli.first.choose_provider"), options=options)
    if provider is None:
        return False
    try:
        if how == "sign_in":
            print(t("cli.chatgpt.consent"))
            chatgpt_service().login_loopback()
        else:
            return _ask_key(provider)
    except (ChatGPTAuthError, SettingsError) as exc:
        print(t("cli.first.failed", detail=exc))
        return True
    if error := _listed(provider).error:
        print(t("cli.first.failed", detail=error))
    return True


def _ask_key(provider: ProviderSpec) -> bool:
    """Ask until the provider takes a key; an empty line goes back to the list."""
    while key := prompt_toolkit.prompt(t("cli.first.key", name=provider.name), is_password=True).strip():
        secrets_service().set(provider.key_env, key)
        listed = _listed(provider)
        if not listed.refused:
            if listed.error:
                # Not reachable now; the key may still be right, and the known models can be chosen.
                print(t("cli.first.failed", detail=listed.error))
            break
        secrets_service().set(provider.key_env, None)
        print(t("cli.first.refused", name=provider.name))
    return True


def _listed(provider: ProviderSpec) -> ListedModels:
    print(t("cli.first.checking", name=provider.name))
    return model_directory().refresh(provider.id, refresh_metadata=False)


__all__ = ["choose_first_model", "open_with_model"]
