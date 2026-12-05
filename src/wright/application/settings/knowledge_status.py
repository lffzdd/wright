"""Read-only readiness check for optional knowledge_search configuration.

Checks filesystem presence and SiliconFlow credential readiness without
importing external RAG code, so Settings can explain what is missing before a
session starts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from ...domain.model.settings import KnowledgeSettings

ApiKeyStatus = Literal["ok", "key_missing", "provider_missing", "provider_disabled", "error"]


def _resolved_path(raw: str) -> Path | None:
    text = raw.strip()
    return Path(text).expanduser().resolve() if text else None


def inspect_knowledge_status(
    knowledge: KnowledgeSettings,
    *,
    has_api_key: bool,
    api_key_status: ApiKeyStatus | None = None,
    api_key_reason: str = "",
) -> dict[str, Any]:
    """Return per-requirement readiness for ``knowledge_search``."""
    rag_dir = _resolved_path(knowledge.rag_dir)
    rag_dir_ok = bool(rag_dir is not None and (rag_dir / "rag_chain.py").is_file())

    index_override = _resolved_path(knowledge.index)
    if index_override is not None:
        index_path: Path | None = index_override
    elif rag_dir is not None:
        index_path = rag_dir / "simple_index.json"
    else:
        index_path = None
    index_ok = bool(index_path is not None and index_path.is_file())

    api_key_ok = bool(has_api_key)
    key_state: ApiKeyStatus = api_key_status or ("ok" if api_key_ok else "key_missing")
    return {
        "enabled": knowledge.enabled,
        "ready": rag_dir_ok and index_ok and api_key_ok,
        "rag_dir": {
            "configured": rag_dir is not None,
            "ok": rag_dir_ok,
            "path": str(rag_dir) if rag_dir is not None else "",
        },
        "index": {
            "configured": index_override is not None,
            "ok": index_ok,
            "path": str(index_path) if index_path is not None else "",
        },
        "api_key": {
            "ok": api_key_ok,
            "status": key_state,
            "reason": "" if api_key_ok else api_key_reason,
            "env": "SILICONFLOW_API_KEY",
        },
    }
