"""Knowledge retrieval domain models and types."""

from __future__ import annotations

from dataclasses import dataclass, replace

MAX_HIT_CONTENT_CHARS = 2_000
MAX_SEARCH_OUTPUT_CHARS = 8_000
MAX_TOP_K = 10


class KnowledgeUnavailable(RuntimeError):
    """检索能力当前不可用；工具层应转成 ToolResult.fail，而不是炸掉回合。"""


@dataclass(frozen=True)
class StoredDocument:
    """One indexed file: where it is, what its content hashed to, and its last seen stat."""

    path: str
    hash: str
    size: int
    mtime_ns: int
    chunks: int = 0


@dataclass(frozen=True)
class KnowledgeChunk:
    """A bounded piece of one document; ``embedding`` is empty without an embedding model."""

    path: str
    index: int
    content: str
    line: int | None = None
    embedding: tuple[float, ...] = ()


@dataclass(frozen=True)
class KnowledgeHit:
    content: str
    score: float
    source: str = ""
    line: int | None = None
    chunk_index: int | None = None
    chunk_total: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "content": self.content,
            "score": self.score,
            "source": self.source,
            "line": self.line,
            "chunk_index": self.chunk_index,
            "chunk_total": self.chunk_total,
        }


def truncate_hits(
    hits: list[KnowledgeHit],
    *,
    max_content_chars: int = MAX_HIT_CONTENT_CHARS,
    max_total_chars: int = MAX_SEARCH_OUTPUT_CHARS,
) -> tuple[list[KnowledgeHit], bool]:
    """截断单条正文和总输出，避免检索结果淹没上下文。"""
    truncated = False
    bounded: list[KnowledgeHit] = []
    used = 0
    for hit in hits:
        content = hit.content
        if len(content) > max_content_chars:
            content = content[:max_content_chars]
            truncated = True
        remaining = max_total_chars - used
        if remaining <= 0:
            truncated = True
            break
        if len(content) > remaining:
            content = content[:remaining]
            truncated = True
        bounded.append(replace(hit, content=content))
        used += len(content)
    return bounded, truncated


__all__ = [
    "MAX_HIT_CONTENT_CHARS",
    "MAX_SEARCH_OUTPUT_CHARS",
    "MAX_TOP_K",
    "KnowledgeChunk",
    "KnowledgeHit",
    "KnowledgeUnavailable",
    "StoredDocument",
    "truncate_hits",
]
