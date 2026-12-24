"""Final-answer completion gate.

Structural and deterministic: unfinished plans, in-flight tools, and claimed
writes that are missing from disk. It runs after the model has already streamed
a candidate answer, and only decides whether the agent loop may stop. A
rejection is fed back so the agent can keep using its own tools.

There is no second-model reviewer. Claims like "tests passed" are the main
agent's job to substantiate with tool results.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ..model.session import Session
from ..model.tool_names import FILE_CHANGE_TOOLS, SUBMIT_RESULT, called_tool

_RETRY_INSTRUCTION = (
    "Do not repeat the same final answer. Use the available tools to supply "
    "the missing evidence or work, update the plan, and then answer again."
)


@dataclass(frozen=True)
class VerificationIssue:
    code: str
    message: str
    params: Mapping[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {"code": self.code, "message": self.message}
        if self.params:
            payload["params"] = dict(self.params)
        return payload


@dataclass(frozen=True)
class VerificationResult:
    approved: bool
    issues: tuple[VerificationIssue, ...] = ()

    @classmethod
    def approve(cls) -> VerificationResult:
        return cls(True)

    @classmethod
    def reject(
        cls, issues: Iterable[VerificationIssue]
    ) -> VerificationResult:
        normalized = tuple(issues)
        if not normalized:
            normalized = (
                VerificationIssue("incomplete", "The verifier did not explain the rejection"),
            )
        return cls(False, normalized)

    def feedback_message(self) -> dict:
        return {
            "role": "user",
            "content": json.dumps(
                {
                    "verification_feedback": {
                        "approved": self.approved,
                        "issues": [issue.to_dict() for issue in self.issues],
                        "instruction": _RETRY_INSTRUCTION,
                    }
                },
                ensure_ascii=False,
            ),
        }


def submitted_result(session: Session, before: Collection[str] = ()) -> dict[str, Any] | None:
    """The last result handed in as data, apart from the calls ``before`` this run."""
    return next((
        execution.call.arguments for call_id, execution in reversed(session.tool_executions.items())
        if call_id not in before and execution.call.name == SUBMIT_RESULT and execution.status == "succeeded"
    ), None)


class Verifier:
    """Deterministic completion checks. No LLM."""

    def verify(
        self, session: Session, final_answer: str = "",
    ) -> VerificationResult:
        del final_answer
        hard_issues = self._structural_issues(session)
        if hard_issues:
            return VerificationResult.reject(hard_issues)
        return VerificationResult.approve()

    @staticmethod
    def _structural_issues(session: Session) -> list[VerificationIssue]:
        issues: list[VerificationIssue] = []
        plan = session.plan_manager
        # blocked 表示计划在等外部条件，可以结束本轮去汇报或提问。
        # 从上一轮带过来、本轮没动过的计划不约束本轮回答，例如用户插了一句提问。
        # 计划模式里写好计划就是答完了，没做的步骤留给用户批准后执行。
        planning = "plan" in session.authorization.effective_modes("default")
        if plan.has_plan and not plan.carried and not planning and plan.status not in {"completed", "blocked"}:
            issues.append(VerificationIssue(
                "plan_incomplete",
                (
                    f"The plan status is {plan.status}. Finish or skip the remaining "
                    "steps, or mark the step that cannot continue as blocked, before the final answer"
                ),
                {"status": str(plan.status)},
            ))

        unfinished = [
            execution.call.id
            for execution in session.tool_executions.values()
            if execution.step > session.active_turn_start_step
            and execution.status in {"pending", "running"}
        ]
        if unfinished:
            issues.append(VerificationIssue(
                "tool_execution_unfinished",
                f"Tool calls are still unfinished: {', '.join(unfinished)}",
                {"call_ids": ", ".join(unfinished)},
            ))
        issues.extend(Verifier._artifact_issues(session))
        return issues

    @staticmethod
    def _artifact_issues(session: Session) -> list[VerificationIssue]:
        """Re-stat files that successful first-party write tools claim to have made."""
        issues: list[VerificationIssue] = []
        workspace = session.workspace_dir.resolve()
        for execution in session.tool_executions.values():
            name, arguments = called_tool(execution.call.name, execution.call.arguments)
            if (
                execution.step <= session.active_turn_start_step
                or execution.status != "succeeded"
                or name not in FILE_CHANGE_TOOLS
            ):
                continue
            raw_path = arguments.get("file")
            if not isinstance(raw_path, str) or not raw_path:
                continue
            # Where it may write was decided when it ran; a temporary or approved
            # folder outside the workspace is as good a place as any.
            if not (workspace / raw_path).is_file():
                issues.append(VerificationIssue(
                    "artifact_missing",
                    f"A tool reported a successful write, but the file is not on disk: {raw_path}",
                    {"path": raw_path},
                ))
        return issues


class ResultVerifier(Verifier):
    """Also asks for the result as data, which a script waits for."""

    def __init__(self, session: Session) -> None:
        # A resumed session may hold the result of an earlier run.
        self._before = frozenset(session.tool_executions)

    def verify(self, session: Session, final_answer: str = "") -> VerificationResult:
        found = super().verify(session, final_answer)
        if not found.approved or submitted_result(session, self._before) is not None:
            return found
        return VerificationResult.reject([VerificationIssue(
            "result_missing", f"The result has not been handed in. Call {SUBMIT_RESULT} with it before the final answer",
        )])
