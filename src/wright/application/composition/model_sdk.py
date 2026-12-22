"""Load the model SDK of an interactive session while the person is still reading the first screen."""

from __future__ import annotations

import threading
from pathlib import Path

from ...core.logger import get_logger
from ...domain.model.llm.catalog import choose_protocol
from ...infrastructure.llm.llm import load_sdk
from .runtime import model_router
from .settings import load_settings

logger = get_logger(__name__)

# Long enough for the first screen or page, which would otherwise share the interpreter with the import.
_DELAY_SECONDS = 1.0


def preload_model_sdk(
    project_root: Path, *, model: str | None = None, transport: str | None = None, delay: float = _DELAY_SECONDS,
) -> threading.Timer:
    """Import, in the background, what the first message needs, so it does not wait for that.

    Only a head start: the first request loads whatever is still missing and
    reports a broken SDK or an unusable model itself.
    """

    def run() -> None:
        try:
            llm = load_settings(project_root).llm
            load_sdk(choose_protocol(model_router(llm).route(model or llm.model), transport or "auto"))
        except Exception as exc:
            logger.info("model SDK not loaded ahead: %s", exc)

    timer = threading.Timer(delay, run)
    timer.name = "wright-model-sdk"
    timer.daemon = True
    timer.start()
    return timer


__all__ = ["preload_model_sdk"]
