"""Which MCP servers of a repository its user approved: ``~/.wright/mcp_trust.json``.

An answer belongs to one project, one name and what the entry says. When the
repository changes the entry, the answer no longer applies.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...core.file_lock import FileLock
from ...core.logger import get_logger
from ...core.paths import mcp_trust_path
from ...core.true_paths import resolved
from ...domain.model.mcp import mcp_fingerprint
from .files import replace_text

logger = get_logger(__name__)
_LOCK = threading.RLock()


class JsonMcpTrust:
    def __init__(self, project_root: Path) -> None:
        self._project = str(resolved(project_root))

    def answer(self, name: str, entry: object) -> bool | None:
        known = _read().get(self._project, {}).get(name)
        if not isinstance(known, Mapping) or known.get("entry") != mcp_fingerprint(entry):
            return None
        return known.get("approved") is True

    def decide(self, name: str, entry: object, approved: bool | None) -> None:
        target = mcp_trust_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, FileLock(target.with_name(f"{target.name}.lock")):
            projects = _read()
            servers = projects.setdefault(self._project, {})
            if approved is None:
                servers.pop(name, None)
            else:
                servers[name] = {"entry": mcp_fingerprint(entry), "approved": approved}
            if not servers:
                del projects[self._project]
            replace_text(target, json.dumps({"projects": projects}, ensure_ascii=False, indent=2) + "\n", mode=0o600)


def _read() -> dict[str, dict[str, Any]]:
    """An unreadable file approves nothing."""
    target = mcp_trust_path()
    if not target.is_file():
        return {}
    try:
        projects = json.loads(target.read_text(encoding="utf-8"))["projects"]
        return {str(project): dict(servers) for project, servers in projects.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        logger.warning("Ignored %s, so no project MCP server counts as approved: %s", target, exc)
        return {}


__all__ = ["JsonMcpTrust"]
