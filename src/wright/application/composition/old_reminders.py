"""Move the reminders of older versions from the memory database to the schedules of the project."""

from __future__ import annotations

from pathlib import Path

from ...core.logger import get_logger
from ...domain.model.memory import repo_space_id
from ...domain.model.scheduling import PROJECT_SOURCE, TriggerSpec
from ...infrastructure.persistence.memory import memory_dir
from ...infrastructure.persistence.memory.old_commitments import (
    OldCommitment,
    move_commitments,
)
from ..memory.dto import WriteRequest
from ..memory.service import MemoryService
from .memory_assembly import assemble_memory_service
from .stores import open_autonomy_store

logger = get_logger(__name__)


def move_old_reminders(project_root: Path, project_id: str, *, directory: Path | None = None) -> int:
    """Those of this project and those that belong to none. Costs one query when there are none left.

    One without a time to come cannot be a schedule, so it becomes an ordinary memory.
    """
    root = (directory or memory_dir()).expanduser().resolve()
    opened: list[MemoryService] = []

    def memory() -> MemoryService:
        if not opened:
            opened.append(assemble_memory_service(root))
        return opened[0]

    store = None

    def move(item: OldCommitment) -> bool:
        nonlocal store
        if item.due_at is None:
            return _remember(memory(), item)
        store = store or open_autonomy_store(project_root, PROJECT_SOURCE)
        kept = store.create_job(
            name=item.content[:80], prompt=item.content, trigger=TriggerSpec("once", run_at=item.due_at),
            action="notify", job_id=f"job_{item.id}",
        )
        return kept.prompt == item.content.strip()

    try:
        moved = move_commitments(root, repo_space_id(project_id) if project_id else "", move)
    except Exception:
        # They stay where they are, and the next start tries again.
        logger.warning("older reminders could not be moved to the schedules", exc_info=True)
        return 0
    finally:
        if store is not None:
            store.close()
        for service in opened:
            service.store.close()
    if moved:
        logger.info("moved %d older reminders to the schedules", moved)
    return moved


def _remember(service: MemoryService, item: OldCommitment) -> bool:
    outcome = service.write_fact(WriteRequest(
        content=item.content, kind="fact", space_id=item.space_id, subject="user", why="", actor="user", force_new=True,
    ))
    return outcome.ok and outcome.fact is not None


__all__ = ["move_old_reminders"]
