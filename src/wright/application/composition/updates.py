"""The updates of this installation."""

from __future__ import annotations

from functools import lru_cache

from ...core.paths import updates_path
from ...infrastructure.runtime.installation import Installation
from ..settings.updates import Updates
from .settings import load_settings


@lru_cache(maxsize=1)
def updates() -> Updates:
    return Updates(updates_path(), Installation())


def newer_version() -> str:
    """The version to tell the person about; empty when there is none or they do not want to hear of it."""
    return updates().newer() if load_settings(None).updates.check else ""


__all__ = ["newer_version", "updates"]
