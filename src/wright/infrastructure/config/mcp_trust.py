"""Which MCP servers of a repository its user approved: ``~/.wright/mcp_trust.json``."""

from __future__ import annotations

from pathlib import Path

from ...core.paths import mcp_trust_path
from ...domain.model.mcp import mcp_fingerprint
from .project_answers import ProjectAnswers


class JsonMcpTrust:
    def __init__(self, project_root: Path) -> None:
        self._answers = ProjectAnswers(mcp_trust_path(), project_root)

    def answer(self, name: str, entry: object) -> bool | None:
        return self._answers.answer(name, mcp_fingerprint(entry))

    def decide(self, name: str, entry: object, approved: bool | None) -> None:
        self._answers.decide(name, "" if approved is None else mcp_fingerprint(entry), approved)


__all__ = ["JsonMcpTrust"]
