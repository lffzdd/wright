"""Interface locale. This module does not build model prompts."""

from __future__ import annotations

import os
import threading
from collections.abc import Mapping

from ...core.preferences import preference_value, save_preference

DEFAULT_LOCALE = "en"
SUPPORTED_LOCALES = ("en", "zh-CN")
LOCALE_LABELS = {
    "en": "English",
    "zh-CN": "简体中文",
}

_LOCK = threading.RLock()
_current = DEFAULT_LOCALE


def normalize_locale(value: object) -> str:
    """Return a supported locale. Anything else is English."""
    if isinstance(value, str) and value in SUPPORTED_LOCALES:
        return value
    return DEFAULT_LOCALE


def get_locale() -> str:
    with _LOCK:
        return _current


def set_locale(value: object, *, persist: bool = False) -> str:
    """Apply a locale for this process. Persist only when asked."""
    global _current
    locale = normalize_locale(value)
    with _LOCK:
        _current = locale
    if persist:
        save_preference("interface_language", locale)
    return locale


def system_locale(environ: Mapping[str, str]) -> str:
    """The language the terminal is set to, as far as Wright speaks it."""
    value = next((found for name in ("LC_ALL", "LC_MESSAGES", "LANG") if (found := environ.get(name))), "")
    return "zh-CN" if value.lower().startswith("zh") else DEFAULT_LOCALE


def activate_saved_locale() -> str:
    """Load the application preference; until one is saved, follow the system."""
    return set_locale(preference_value("interface_language") or system_locale(os.environ), persist=False)


def language_label(locale: str | None = None) -> str:
    selected = normalize_locale(locale or get_locale())
    return LOCALE_LABELS[selected]


__all__ = [
    "DEFAULT_LOCALE",
    "LOCALE_LABELS",
    "SUPPORTED_LOCALES",
    "activate_saved_locale",
    "get_locale",
    "language_label",
    "normalize_locale",
    "set_locale",
    "system_locale",
]
