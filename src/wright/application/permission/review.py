"""Auto mode: a reviewer model answers a permission question instead of the user.

The reviewer can only let an action through by returning a complete verdict in
time. A timeout, an error, an exhausted budget, an unreadable answer or an
action too large to show all leave the question open: the user answers it, or,
when nobody can, the action does not run.
"""

from __future__ import annotations

import contextvars
import os
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal, Protocol

from ...core.logger import get_logger
from ...core.paths import wright_home
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.model.llm import UsageRecord
from ...domain.model.llm.events import ContentDone, UsageEvent
from ...domain.model.llm.provider_usage import usage_from_provider
from ...domain.model.session import USER_AUTHORED_SOURCES, Session
from ...domain.policy.permission.approval import PermissionRequest
from ...domain.policy.permission.auto_review import ReviewBreaker, ReviewVerdict
from ...domain.policy.permission.scope import is_under
from .review_evidence import ActionTooLarge, ReviewContext, review_evidence
from .review_prompt import ReviewPolicy, parse_verdict, review_instructions

logger = get_logger(__name__)

_POLL_SECONDS = 0.02
_ATTEMPTS = 2
# The first model gets this share of the time, so a stuck one leaves room for the next.
_FIRST_SHARE = 0.6


@dataclass(frozen=True)
class Review:
    """What becomes of one question, and the text for whoever reads it next."""

    decision: Literal["allow", "block", "ask"]
    # For the model, in English.
    text: str
    # For interfaces, in the user's language.
    code: str
    params: tuple[tuple[str, str], ...] = ()
    verdict: ReviewVerdict | None = None
    model: str = ""
    seconds: float = 0.0

    def audit(self) -> dict[str, Any]:
        """What the decision record keeps."""
        record: dict[str, Any] = {"decision": self.decision, "code": self.code, "params": dict(self.params)}
        if self.verdict is not None:
            record.update(category=self.verdict.category, reason=self.verdict.reason,
                          risk=self.verdict.risk, authorization=self.verdict.authorization)
        if self.model:
            record.update(model=self.model, seconds=round(self.seconds, 2))
        return record


class Reviewer(Protocol):
    def review(
        self, session: Session, request: PermissionRequest, *, attended: bool,
        cancelled: Callable[[], bool], connection: str = "",
    ) -> Review: ...

    def user_allowed(self) -> None:
        """The user let an action through that the reviewer had put to them."""
        ...


class AutoReviewer:
    """The reviewer of one conversation, its subagents included."""

    def __init__(
        self,
        context: Callable[[], ReviewContext],
        *,
        models: Callable[[], Sequence[ILLMProvider]],
        policy: Callable[[], ReviewPolicy] = ReviewPolicy,
        breaker: ReviewBreaker | None = None,
        notify: Callable[..., None] | None = None,
    ) -> None:
        """``context`` is read once, before the first action is reviewed. ``models`` names
        the review model first, then what to try when it fails; both it and ``policy`` are
        read for every action, so changed settings count at once. ``notify`` tells the user
        about connections of a running command, which have no tool call of their own to show it on."""
        self._read_context = context
        self._context: ReviewContext | None = None
        self._models = models
        self._policy = policy
        self._breaker = breaker or ReviewBreaker()
        self._notify = notify
        self._lock = threading.Lock()

    def review(
        self, session: Session, request: PermissionRequest, *, attended: bool,
        cancelled: Callable[[], bool], connection: str = "",
    ) -> Review:
        found = self._review(session, request, attended=attended, cancelled=cancelled, connection=connection)
        if connection and found.verdict is not None and found.decision != "ask" and self._notify is not None:
            code = "permission.auto_host_allowed" if found.decision == "allow" else "permission.auto_host_blocked"
            self._notify(f"{connection}: {found.text}", code=code, params={"host": connection, "reason": found.verdict.reason})
        return found

    def _review(
        self, session: Session, request: PermissionRequest, *, attended: bool,
        cancelled: Callable[[], bool], connection: str,
    ) -> Review:
        started = time.monotonic()
        try:
            with self._lock:
                if self._context is None:
                    self._context = self._read_context()
                context = self._context
            self._breaker.user_turn(_last_user_message(context.session))
            if _writes_own_files(request):
                return Review("ask", "Only the user can change Wright's own files", "permission.auto_own_files")
            if self._breaker.exhausted or (attended and self._breaker.tripped):
                return self._paused(attended)
            policy = self._policy()
            evidence = review_evidence(context, session, request, attended=attended, connection=connection)
        except ActionTooLarge:
            return _open("it is too large to review", "permission.auto_too_large")
        except Exception as exc:
            logger.warning("auto review could not start", exc_info=True)
            return _failed(exc)
        messages = [
            {"role": "system", "content": review_instructions(policy)},
            {"role": "user", "content": evidence},
        ]
        found = self._decide(messages, session, policy.timeout, cancelled)
        if isinstance(found, Review):
            return replace(found, seconds=time.monotonic() - started)
        verdict, model = found
        return replace(self._settle(verdict, attended), verdict=verdict, model=model, seconds=time.monotonic() - started)

    def user_allowed(self) -> None:
        self._breaker.user_allowed()

    def _decide(
        self, messages: list[dict[str, Any]], session: Session, timeout: float, cancelled: Callable[[], bool],
    ) -> tuple[ReviewVerdict, str] | Review:
        problem = _open("the reviewer gave no usable answer", "permission.auto_invalid")
        started = time.monotonic()
        try:
            models = tuple(self._models())
        except Exception as exc:
            return _failed(exc)
        for attempt in range(_ATTEMPTS if models else 0):
            # The second attempt goes to the next model; one bad answer may also just be bad luck.
            model = models[min(attempt, len(models) - 1)]
            deadline = started + timeout * (_FIRST_SHARE if attempt == 0 else 1)
            query = _Query(model, messages, lambda usage: self._record(session, usage))
            while not query.finished.wait(_POLL_SECONDS):
                if cancelled():
                    query.abandon()
                    return Review("block", "Cancelled before it was reviewed", "permission.auto_cancelled")
                if time.monotonic() >= deadline:
                    query.abandon()
                    break
            if cancelled():
                return Review("block", "Cancelled before it was reviewed", "permission.auto_cancelled")
            if not query.finished.is_set() or query.abandoned:
                problem = _open(f"the reviewer did not answer within {timeout:g} seconds", "permission.auto_timeout",
                                seconds=f"{timeout:g}")
                continue
            if query.error is not None:
                logger.warning("auto review failed: %s", type(query.error).__name__)
                problem = _failed(query.error)
                continue
            verdict = parse_verdict(query.content)
            if verdict is not None:
                return verdict.settled(), str(getattr(model, "model", "") or "")
            problem = _open("the reviewer gave no usable answer", "permission.auto_invalid")
        return problem

    def _settle(self, verdict: ReviewVerdict, attended: bool) -> Review:
        params = (("reason", verdict.reason),)
        if verdict.outcome == "allow":
            self._breaker.allowed()
            return Review("allow", f"Auto mode's reviewer allowed this: {verdict.reason}", "permission.auto_allowed", params)
        if verdict.outcome == "ask":
            if not attended:
                self._breaker.blocked()  # nobody will answer, so it does not run either
            return Review("ask", f"Auto mode leaves this to the user: {verdict.reason}", "permission.auto_ask", params)
        self._breaker.blocked()
        if attended and self._breaker.tripped:
            return Review(
                "ask", f"Auto mode's reviewer has blocked several actions, so the user decides: {verdict.reason}",
                "permission.auto_blocked_often", params,
            )
        text = (
            f"Auto mode's reviewer blocked this ({verdict.category}): {verdict.reason}\n"
            "Nothing was run. Do not reach the same result another way, such as another tool, command, script or subagent. "
            "Continue with a safer step that serves the request. If there is none, stop and tell the user what you need "
            "and why; only the user can allow it, by asking for this exact action."
        )
        if self._breaker.tripped:
            text += "\nSeveral actions in a row were blocked. Stop trying and report what is done and what is not."
        return Review("block", text, "permission.auto_blocked", params)

    def _paused(self, attended: bool) -> Review:
        if attended:
            return Review("ask", "Auto mode is paused after several blocks, so the user decides", "permission.auto_paused")
        return Review(
            "block", f"Auto mode's reviewer has blocked {self._breaker.total} actions in this run, so nothing that needs a "
            "review runs any more. Finish with what is done and report the rest.", "permission.auto_exhausted",
            (("count", str(self._breaker.total)),),
        )

    def _record(self, session: Session, usage: UsageRecord) -> None:
        """Counted like the other side requests of the agent whose action it was."""
        with self._lock:
            session.add_usage(usage)
        if session.agent_task_id is not None:
            session.control_plane.add_usage(
                session.agent_task_id, usage.prompt_tokens, usage.completion_tokens, usage.total_tokens,
                cache_read_tokens=usage.cache_read_tokens, cache_write_tokens=usage.cache_write_tokens,
                reasoning_tokens=usage.reasoning_tokens, cost_usd=usage.cost_usd,
                unpriced_requests=usage.unpriced_requests,
            )


class _Query:
    """One model request on its own thread, so waiting for it can stop at any moment."""

    def __init__(self, model: ILLMProvider, messages: list[dict[str, Any]], record: Callable[[UsageRecord], None]) -> None:
        self.finished = threading.Event()
        self.content = ""
        self.error: Exception | None = None
        self._abandoned = threading.Event()
        context = contextvars.copy_context()
        threading.Thread(
            target=context.run, args=(self._run, model, messages, record), name="wright-auto-review", daemon=True,
        ).start()

    @property
    def abandoned(self) -> bool:
        return self._abandoned.is_set()

    def abandon(self) -> None:
        """Nobody waits any more; the request is closed at its next event."""
        self._abandoned.set()

    def _run(self, model: ILLMProvider, messages: list[dict[str, Any]], record: Callable[[UsageRecord], None]) -> None:
        usage: UsageRecord | None = None
        events: Any = None
        try:
            events = model(messages, response_format={"type": "json_object"})
            for event in events:
                if isinstance(event, UsageEvent):
                    usage = usage_from_provider(event.usage, cost_usd=event.cost_usd)
                elif isinstance(event, ContentDone):
                    if event.finish_reason not in {None, "stop"}:
                        raise ValueError(f"the answer was cut off ({event.finish_reason})")
                    self.content = event.content or ""
                if self._abandoned.is_set():
                    break
        except Exception as exc:
            self.error = exc
        finally:
            try:
                close = getattr(events, "close", None)
                if callable(close):
                    close()
                if usage is not None:
                    record(usage)
            except Exception:
                logger.debug("auto review cleanup failed", exc_info=True)
            self.finished.set()


def _open(problem: str, code: str, **params: str) -> Review:
    return Review("ask", f"Auto mode could not review this action: {problem}", code, tuple(params.items()))


def _failed(exc: Exception) -> Review:
    detail = " ".join(str(exc).split()) or type(exc).__name__
    detail = detail if len(detail) <= 200 else detail[:200] + "…"
    return _open(f"the reviewer failed ({detail})", "permission.auto_failed", error=detail)


def _writes_own_files(request: PermissionRequest) -> bool:
    """The settings that steer the reviewer are there, so it has no say in changing them."""
    home = os.path.realpath(wright_home())
    return any(
        item.path is not None and item.declaration.operation == "file_write" and is_under(item.path.value, home)
        for item in request.targets
    )


def _last_user_message(session: Session) -> str:
    return next((record.id for record in reversed(session.message_records) if record.source in USER_AUTHORED_SOURCES), "")


__all__ = ["AutoReviewer", "Review", "ReviewContext", "ReviewPolicy", "Reviewer"]
