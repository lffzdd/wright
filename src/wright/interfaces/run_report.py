"""What a script gets back about the runs of a session."""

from __future__ import annotations

from typing import Any

from ..application.workspace.journal import SessionChangeJournal
from .i18n import failure_text


def report_runs(state: Any, runs: list[Any], turns: list[Any], usage: dict[str, Any]) -> dict[str, Any]:
    """The last of ``runs`` decides the outcome; ``turns`` are the model replies they consist of."""
    last = runs[-1] if runs else None
    return {
        "status": last.status if last else "failed",
        "answer": final_answers(turns),
        "error": failure_text(last.error_code, last.error_params, fallback=last.error) if last else "",
        "error_code": last.error_code if last else "",
        "session_id": state.session_id,
        "workspace": str(state.workspace_dir),
        "model": state.model_name,
        "steps": sum(len(run.step_ids) for run in runs),
        "usage": usage,
        "changes": changed_files(state),
    }


def changed_files(state: Any) -> list[dict[str, Any]]:
    """The changed files; a renamed one is listed once, under its new name."""
    return [
        {
            "path": change["path"], "additions": change["additions"], "deletions": change["deletions"],
            **({"renamed_from": change["old_path"]} if change.get("old_path") else {}),
        }
        for change in SessionChangeJournal(state).projection()["changes"] if not change.get("new_path")
    ]


def report_run(handle: Any, run_id: str) -> dict[str, Any]:
    """The report on one run of an open session."""
    state = handle.runtime.session_state
    run = state.runs.get(run_id)
    turns = [turn for turn in state.turns if turn.run_id == run_id]
    return report_runs(state, [run] if run is not None else [], turns, dict(run.usage) if run is not None else {})


def final_answers(turns: list[Any]) -> str:
    """Every final answer in order: finished background work wakes the agent, and its remark must not hide the answer.

    An answer that was sent back because work was left gives way to the next one.
    """
    answers: list[str] = []
    sent_back = False
    for turn in turns:
        text = turn.parsed.get("final_answer") if isinstance(turn.parsed, dict) else ""
        if not text:
            continue
        if sent_back:
            answers.pop()
        answers.append(text)
        sent_back = turn.verification is not None and not turn.verification.approved
    return "\n\n".join(answers)


__all__ = ["changed_files", "final_answers", "report_run", "report_runs"]
