"""Knowledge retrieval domain models and types."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ...common.errors import DomainError

MAX_HIT_CONTENT_CHARS = 2_000
MAX_SEARCH_OUTPUT_CHARS = 8_000
MAX_TOP_K = 10


class KnowledgeUnavailable(RuntimeError):
    """检索能力当前不可用；工具层应转成 ToolResult.fail，而不是炸掉回合。"""


class KnowledgeError(DomainError):
    """A document, folder or page that cannot be added."""


# Whose documents they are, in front of a source's id where someone refers to it.
PROJECT_SCOPE = "project"
EVERYWHERE_SCOPE = "everywhere"


@dataclass(frozen=True)
class KnowledgeSource:
    """A file, folder or web page to search, and whether it is there."""

    # What the person named it by: a path, a file name, or an address.
    entry: str
    path: str
    ok: bool = True
    reason: str = ""
    # Its documents are stored as ``key`` itself, or under ``key/``.
    key: str = ""
    id: str = ""
    # ``path`` is read where it is, ``file`` is a copy, ``page`` is a copy of a web page.
    kind: str = "path"
    # When the page was fetched.
    fetched: float = 0


@dataclass(frozen=True)
class StoredDocument:
    """One indexed file: where it is, what its content hashed to, and its last seen stat."""

    path: str
    hash: str
    size: int
    mtime_ns: int
    chunks: int = 0
    # The embedding model its vectors came from; empty without vectors.
    model: str = ""


@dataclass(frozen=True)
class KnowledgeChunk:
    """A bounded piece of one document; ``embedding`` is empty without an embedding model."""

    path: str
    index: int
    content: str
    line: int | None = None
    embedding: tuple[float, ...] = ()
    page: int | None = None


@dataclass(frozen=True)
class KnowledgeHit:
    content: str
    score: float
    source: str = ""
    line: int | None = None
    chunk_index: int | None = None
    chunk_total: int | None = None
    page: int | None = None
    # How it was found: ``keyword``, ``vector`` or both.
    methods: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "content": self.content,
            "score": self.score,
            "source": self.source,
            "line": self.line,
            **({"page": self.page} if self.page else {}),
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
    "EVERYWHERE_SCOPE",
    "MAX_HIT_CONTENT_CHARS",
    "MAX_SEARCH_OUTPUT_CHARS",
    "MAX_TOP_K",
    "PROJECT_SCOPE",
    "KnowledgeChunk",
    "KnowledgeError",
    "KnowledgeHit",
    "KnowledgeSource",
    "KnowledgeUnavailable",
    "StoredDocument",
    "truncate_hits",
]
