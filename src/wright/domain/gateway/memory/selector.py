"""Selector port: choose candidate ids. It does not open a store."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class SelectorChoice:
    """Ids proposed by one selector response.

    ``failed`` means the response as a whole is unusable. Episode injection
    must then stay empty. ``episodes_usable`` is false when the episode field
    itself has the wrong shape, even if fact ids parsed.
    """

    fact_ids: tuple[str, ...] = ()
    episode_ids: tuple[str, ...] = ()
    matter_ids: tuple[str, ...] = ()
    failed: bool = False
    episodes_usable: bool = True
    failure_type: str = ""
    search_terms: tuple[str, ...] = ()


class IContextSelector(ABC):
    """One shared selection request over fact, matter and episode candidates."""

    @abstractmethod
    def select(
        self,
        *,
        task: str,
        fact_manifest: str,
        episode_manifest: str,
        allow_expansion: bool = False,
        chosen: str = "",
        matter_manifest: str = "",
    ) -> SelectorChoice:
        """Propose candidate ids and, if requested, alternative local search terms.

        ``chosen`` lists what an earlier pass already selected, as context only.
        ``matter_manifest`` is passed only when the user has something under way.
        """
        ...


__all__ = ["IContextSelector", "SelectorChoice"]
