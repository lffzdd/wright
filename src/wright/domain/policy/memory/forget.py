"""Only explicit links within the target space can extend a forget request."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from ...model.memory import EpisodeRecord, Fact, Matter, is_locator, parse_locator


def source_id(source: str) -> str:
    if is_locator(source):
        try:
            return parse_locator(source).episode_id
        except ValueError:
            return ""
    return source


def forget_targets(
    target_id: str,
    facts: Sequence[Fact],
    episodes: Sequence[EpisodeRecord],
    matters: Sequence[Matter] = (),
) -> list[str]:
    """Follow history backwards only. Never expand from a value or a topic name."""
    prior: dict[str, list[str]] = defaultdict(list)
    dependents: dict[str, list[str]] = defaultdict(list)
    remaining: dict[str, set[str]] = {}
    for fact in facts:
        if fact.status == "superseded" and fact.superseded_by:
            prior[fact.superseded_by].append(fact.id)
        if fact.origin == "agent_inferred" and fact.sources:
            remaining[fact.id] = {source_id(source) for source in fact.sources}
            for source in remaining[fact.id]:
                dependents[source].append(fact.id)
    for matter in matters:
        if matter.sources:
            remaining[matter.id] = {source_id(source) for source in matter.sources}
            for source in remaining[matter.id]:
                dependents[source].append(matter.id)
    for episode in episodes:
        if episode.memory_fact_id:
            dependents[episode.memory_fact_id].append(episode.id)

    # An inference removed as a consequence does not authorize deleting its
    # independently sourced predecessors.
    targets = [target_id]
    seen = {target_id}
    for current in targets:
        for previous in prior[current]:
            if previous not in seen:
                targets.append(previous)
                seen.add(previous)
    for current in targets:
        for item in dependents[current]:
            if item in remaining:
                remaining[item].discard(current)
                if remaining[item]:
                    continue
            if item not in seen:
                targets.append(item)
                seen.add(item)
    return targets
