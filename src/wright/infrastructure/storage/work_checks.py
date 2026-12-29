"""The questions kept for a work, with the answers it gave: ``works/checks/<id>.json`` in the user's Wright home.

Apart from the work itself: they are the user's own and may hold what is nobody else's business, so a work that is
given away leaves them behind, and one that comes with Wright is not changed by them.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...core.logger import get_logger
from ...domain.model.work import MAX_WORK_ID_CHARS, WORK_ID_RE, WorkError

logger = get_logger(__name__)

# Of this process: several answers may arrive at once.
_LOCK = threading.RLock()


class FileWorkChecks:
    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def _path(self, work_id: str) -> Path:
        if len(work_id) > MAX_WORK_ID_CHARS or WORK_ID_RE.fullmatch(work_id) is None:
            raise WorkError(f"no such work: {work_id}")
        return self._directory / f"{work_id}.json"

    def load(self, work_id: str) -> list[dict[str, Any]]:
        path = self._path(work_id)
        try:
            found = json.loads(path.read_text(encoding="utf-8"))["checks"]
            return [item for item in found if isinstance(item, dict) and item.get("id") and item.get("prompt")]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise WorkError(f"the test questions cannot be read: {path}: {exc}") from exc

    def change(self, work_id: str, change: Callable[[list[dict[str, Any]]], list[dict[str, Any]]]) -> None:
        with _LOCK:
            path, made = self._path(work_id), change(self.load(work_id))
            if not made:
                path.unlink(missing_ok=True)
                return
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = path.with_suffix(f".{os.getpid()}.tmp")
            temporary.write_text(json.dumps({"checks": made}, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(temporary, path)

    def delete(self, work_id: str) -> None:
        self._path(work_id).unlink(missing_ok=True)


__all__ = ["FileWorkChecks"]
