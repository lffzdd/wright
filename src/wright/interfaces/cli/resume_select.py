"""Ask which checkpoint to resume. Callers that cannot prompt must pass an id."""

from __future__ import annotations

from ...core.lazy_import import lazy_module
from ...domain.model.session.errors import CheckpointError
from ..i18n import t

# The TUI passes this chooser along but asks through it only for a bare --resume.
prompt_toolkit = lazy_module("prompt_toolkit")


def choose_resume_session(recent: list[dict]) -> str:
    """Print a numbered history menu and return the chosen session id."""
    if not recent:
        raise CheckpointError(t("cli.no_checkpoints"))
    print("\n" + t("cli.choose_session"))
    for index, item in enumerate(recent, 1):
        goal = item["user_goal"] or t("cli.no_goal")
        if len(goal) > 40:
            goal = goal[:37] + "..."
        print(
            f"  [{index}] {item['saved_at']} ({item['session_id']}) "
            f'| "{goal}" (status: {item["status"]})'
        )
    print()
    choice = prompt_toolkit.prompt(t("cli.choice_prompt")).strip()
    selected = 0
    if choice:
        try:
            selected = int(choice) - 1
        except ValueError:
            raise CheckpointError(t("cli.choice_invalid", choice=choice)) from None
    if not 0 <= selected < len(recent):
        raise CheckpointError(t("cli.choice_range", choice=choice))
    return recent[selected]["session_id"]
