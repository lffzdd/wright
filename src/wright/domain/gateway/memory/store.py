"""One store for every kind of memory record.

Spaces, facts, matters, episodes and the change log share one database so
a consolidation pass can change several records atomically.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from ...model.memory import ChangeRecord, EpisodeRecord, Fact, Matter, Space
from ...model.memory.queued_turn import QueuedTurn


class IMemoryStore(ABC):
    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Group writes. Nested use joins the outer transaction."""
        yield

    # spaces
    @abstractmethod
    def upsert_space(self, space: Space) -> Space: ...

    @abstractmethod
    def get_space(self, space_id: str) -> Space | None: ...

    @abstractmethod
    def list_spaces(self) -> list[Space]: ...

    # facts
    @abstractmethod
    def insert_fact(self, fact: Fact) -> Fact: ...

    @abstractmethod
    def replace_fact(self, fact: Fact, *, expected_revision: int | None = None) -> Fact:
        """Write ``fact`` over the stored row. Raises MemoryConflictError on a stale revision."""

    @abstractmethod
    def get_fact(self, fact_id: str) -> Fact | None: ...

    @abstractmethod
    def list_facts(
        self,
        *,
        space_ids: Sequence[str] | None = None,
        statuses: Sequence[str] | None = ("active",),
        tiers: Sequence[str] | None = None,
        limit: int | None = None,
    ) -> list[Fact]: ...

    @abstractmethod
    def touch_facts(self, fact_ids: Sequence[str], at: str) -> None:
        """Record a use without bumping the revision."""

    @abstractmethod
    def purge_fact(self, fact_id: str) -> None: ...

    # matters
    @abstractmethod
    def insert_matter(self, matter: Matter) -> Matter: ...

    @abstractmethod
    def replace_matter(self, matter: Matter, *, expected_revision: int | None = None) -> Matter:
        """Write ``matter`` over the stored row. Raises MemoryConflictError on a stale revision."""

    @abstractmethod
    def get_matter(self, matter_id: str) -> Matter | None: ...

    @abstractmethod
    def list_matters(
        self, *, space_ids: Sequence[str] | None = None, statuses: Sequence[str] | None = ("open",),
    ) -> list[Matter]:
        """Last changed first."""

    @abstractmethod
    def purge_matter(self, matter_id: str) -> None: ...

    # episodes
    @abstractmethod
    def save_episode(self, episode: EpisodeRecord) -> EpisodeRecord:
        """Insert once. Saving the same id again keeps the first record."""

    @abstractmethod
    def replace_episode(self, episode: EpisodeRecord) -> EpisodeRecord: ...

    @abstractmethod
    def get_episode(self, episode_id: str) -> EpisodeRecord | None: ...

    @abstractmethod
    def list_episodes(
        self, *, space_ids: Sequence[str] | None = None, limit: int | None = None
    ) -> list[EpisodeRecord]:
        """Newest first."""

    @abstractmethod
    def delete_episode(self, episode_id: str) -> bool: ...

    @abstractmethod
    def list_vectors(self, model: str, item_ids: Sequence[str]) -> dict[str, tuple[str, Sequence[float]]]:
        """``{item id: (digest of the text, vector)}`` as computed by one embedding model."""

    @abstractmethod
    def save_vectors(self, model: str, vectors: Mapping[str, tuple[str, Sequence[float]]]) -> None:
        """Keep vectors of facts and episodes that still exist. They are deleted with them."""

    # change log
    @abstractmethod
    def append_change(
        self,
        *,
        at: str,
        actor: str,
        action: str,
        target_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        note: str = "",
        scope: str = "",
    ) -> ChangeRecord: ...

    @abstractmethod
    def list_changes(
        self, *, limit: int = 100, target_id: str = "", scopes: Sequence[str] | None = None
    ) -> list[ChangeRecord]: ...

    @abstractmethod
    def scrub_changes(self, target_id: str) -> None:
        """Clear the snapshots and notes for ``target_id``, preserving audit rows and scope."""

    @abstractmethod
    def get_change(self, change_id: int) -> ChangeRecord | None: ...

    @abstractmethod
    def mark_reverted(self, change_id: int) -> None: ...

    # small key/value state, for example the last consolidation time
    @abstractmethod
    def get_meta(self, key: str) -> str | None: ...

    @abstractmethod
    def set_meta(self, key: str, value: str) -> None: ...

    # turns still to be read for memories
    @abstractmethod
    def queue_turn(self, turn: QueuedTurn) -> None: ...

    @abstractmethod
    def hold_queued_turn(self, root_run_id: str, holder: str, *, now: float, until: float, counts: bool = True) -> bool:
        """Take the turn, unless another session holds it or it is gone. ``counts``: a try at reading it."""

    @abstractmethod
    def list_queued_turns(self, space_ids: Sequence[str], *, free_at: float, limit: int) -> list[QueuedTurn]:
        """The oldest ones that nobody holds at that time."""

    @abstractmethod
    def drop_queued_turns(self, root_run_ids: Sequence[str]) -> None: ...

    @abstractmethod
    def drop_queued_turns_in(self, space_id: str | None) -> None:
        """All of a space, or of every space without one."""

    @abstractmethod
    def drop_stale_queued_turns(self, *, created_before: float, tries: int, free_at: float) -> None:
        """Those older than that, and those tried that often that nobody holds at that time."""

    @abstractmethod
    def erase_residue(self) -> bool:
        """Overwrite what deleted records left in the files, after the transaction commits.

        Returns False when a transaction is open or another connection kept
        some of it for now; the next call finishes the job.
        """


__all__ = ["IMemoryStore"]
