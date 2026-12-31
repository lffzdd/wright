"""The skill catalog with the skills turned off in settings left out."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, replace

from ...domain.gateway.skills import ISkillCatalog
from ...domain.model.settings import SettingsError
from ...domain.model.skills import SkillDefinition, SkillMeta, SkillNotFoundError


@dataclass(frozen=True, slots=True)
class SkillsOff:
    """The skills switched off: in every project, and in the open one besides."""

    everywhere: tuple[str, ...] = ()
    project: tuple[str, ...] = ()

    def ids(self) -> frozenset[str]:
        return frozenset((*self.everywhere, *self.project))


class EnabledSkills:
    """An ``ISkillCatalog`` that hides disabled skills from the model.

    ``off`` is asked on every lookup, so a switch flipped in settings
    applies from the next request. ``has_skills`` still answers for every
    skill on disk: the loader's schema stays in the tool list, which keeps the
    prompt cache, and only the catalog reminder at the end of the request
    changes.
    """

    def __init__(
        self,
        inner: ISkillCatalog,
        off: Callable[[], SkillsOff],
        write: Callable[[SkillsOff, SkillsOff], None] | None = None,
        only: Callable[[], Collection[str]] = tuple,
        of_project: Callable[[SkillMeta], bool] = lambda meta: False,
    ) -> None:
        """``write`` gets the lists as they were and as they are to be.

        ``only``: the skills this conversation is kept to; none of them is all.
        ``of_project``: whether a skill belongs to the open project, so that no other one has it.
        """
        self.inner = inner
        self._off = off
        self._of_project = of_project
        self._write = write
        self._only = only

    def disabled(self) -> frozenset[str]:
        return self._off().ids()

    def has_skills(self) -> bool:
        return self.inner.has_skills()

    def list_metas(self, query: str = "") -> list[SkillMeta]:
        off, only = self.disabled(), self._only()
        return [meta for meta in self.inner.list_metas(query) if meta.id not in off and (not only or meta.id in only)]

    def all_metas(self) -> list[SkillMeta]:
        """Every skill on disk, the disabled ones included, for the switches."""
        return self.inner.list_metas()

    def set_enabled(self, skill_id: str, enabled: bool, *, here: bool = False) -> None:
        """Turn one skill on, or off in every project.

        ``here`` turns it off in the open project only, as does a skill that is the project's own.
        Raises ``SkillNotFoundError`` for an id not on disk; the writer may
        raise ``SettingsError`` when the list cannot be saved.
        """
        meta = next((meta for meta in self.all_metas() if meta.id == skill_id), None)
        if meta is None:
            raise SkillNotFoundError(f"Unknown skill: {skill_id}")
        if self._write is None:
            raise SettingsError("skill switches cannot be saved here")
        current = self._off()
        if enabled:
            updated = SkillsOff(*(tuple(item for item in ids if item != skill_id) for ids in (current.everywhere, current.project)))
        elif here or self._of_project(meta):
            updated = replace(current, project=tuple(dict.fromkeys((*current.project, skill_id))))
        else:
            updated = replace(current, everywhere=tuple(dict.fromkeys((*current.everywhere, skill_id))))
        if updated != current:
            self._write(current, updated)

    def off_here(self) -> frozenset[str]:
        """The skills that only the open project goes without, and others still have."""
        off = self._off()
        own = {meta.id for meta in self.all_metas() if self._of_project(meta)}
        return frozenset(off.project) - frozenset(off.everywhere) - own

    def get(self, skill_id: str) -> SkillDefinition:
        definition = self.inner.get(skill_id)
        if definition.id in self.disabled():
            raise SkillNotFoundError(
                f"Skill {definition.id} is turned off (skills.disabled); "
                "ask the user to turn it on before using it."
            )
        if (only := self._only()) and definition.id not in only:
            raise SkillNotFoundError(f"Skill {definition.id} is not one of those this preset has.")
        return definition

    def scan_errors(self) -> tuple[str, ...]:
        return self.inner.scan_errors()

    def rows(self) -> list[dict]:
        """Every skill there is here and whether the model is offered it."""
        off, here, only = self.disabled(), self.off_here(), self._only()
        return [
            {"id": meta.id, "name": meta.name, "description": meta.description, "enabled": meta.id not in off,
             "off_here": meta.id in here}
            for meta in sorted(self.all_metas(), key=lambda meta: meta.id)
            if not only or meta.id in only
        ]


__all__ = ["EnabledSkills", "SkillsOff"]
