"""Where the workbench shows the blocks of each preset: ``works/layouts.json``, apart from what the presets are.

So arranging one that comes with Wright does not make it the user's own, and sharing one does not hand it on.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from ...core.json_file import changing_json
from ...core.logger import get_logger
from ...core.open_files import once_free

logger = get_logger(__name__)

# What a preset begins with. No preset can have this id.
_START = "(start)"


class WorkLayouts:
    def __init__(self, path: Path) -> None:
        self._path = path

    def _read(self) -> dict[str, list[str]]:
        try:
            values = json.loads(once_free(lambda: self._path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("the arrangement of the presets cannot be read: %s", exc)
            return {}
        return values if isinstance(values, dict) else {}

    def all(self, shared: Sequence[str]) -> dict[str, tuple[str, ...]]:
        """By preset, and under "" that of every other one. ``shared``: the one they all had before each had its own."""
        found = {
            str(name): tuple(str(item) for item in values) for name, values in self._read().items() if isinstance(values, list)
        }
        return {"": found.pop(_START, tuple(shared)), **found}

    def put(self, work_id: str, layout: Sequence[str] | None, shared: Sequence[str]) -> None:
        """``None`` forgets it. From the first change on, the shared one no longer reaches the presets."""
        with changing_json(self._path) as values:
            values.setdefault(_START, list(shared))
            if layout is None:
                values.pop(work_id, None)
            else:
                values[work_id] = list(layout)

    def keep_start(self, shared: Sequence[str]) -> None:
        """Before the default is arranged anew, which is not to move the blocks of the presets."""
        with changing_json(self._path) as values:
            values.setdefault(_START, list(shared))


__all__ = ["WorkLayouts"]
