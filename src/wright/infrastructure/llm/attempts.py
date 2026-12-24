"""Carry one model request through failures, and keep it interruptible.

An attempt runs on a thread of its own, because a blocked socket read cannot be
stopped from outside. While nothing arrives, the reader gets ``ModelWaiting``
events, so it can stop at any moment: during a silent model as well as during
the wait before the next attempt.

An attempt is repeated only while it has produced nothing. After the first
piece the text is already on the screen, so the failure goes up as
``ReplyInterrupted`` and the agent loop decides. Tools never run from an
unfinished reply, so neither path can run one twice.
"""

from __future__ import annotations

import contextvars
import queue
import random
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from ...domain.model.llm.events import LLMEvent, ModelRetry, ModelWaiting
from ...domain.model.llm.model_errors import (
    NoAnswer,
    ReplyEnded,
    ReplyInterrupted,
    error_chain,
    is_silence,
    is_transient,
)

POLL_SECONDS = 0.1
# A longer wait asked for by the provider is reported instead of sat out.
MAX_SERVER_WAIT = 120.0
# OpenAI confirms a request within 1 to 3 seconds and only then thinks.
FIRST_SIGN_SECONDS = 45.0


def with_retries(
    attempt: Callable[[], Iterator[LLMEvent]], *, attempts: int, base_wait: float, max_wait: float,
    first_sign: float | None = None,
) -> Iterator[LLMEvent]:
    """Events of the first attempt that gets an answer; ``ModelRetry`` comes before each further one.

    ``first_sign`` is for a server that says at once that it is working on a
    request, by a ``ModelWaiting`` of the attempt: the first attempt is given up
    when nothing at all came for so many seconds. Further ones wait as usual.
    """
    number = 1
    while True:
        started = False
        try:
            for event in _interruptible(attempt, first_sign if number == 1 and attempts > 1 else None):
                started = started or not isinstance(event, ModelWaiting)
                yield event
            return
        except Exception as exc:
            if started:
                if is_transient(exc):
                    raise ReplyInterrupted(f"The reply was cut off: {exc}") from exc
                raise
            wait = _wait_before_retry(exc, number, attempts, base_wait, max_wait)
            if wait is None:
                raise
            failure = exc
        number += 1
        yield ModelRetry(failure, wait, number, attempts)
        deadline = time.monotonic() + wait
        while (left := deadline - time.monotonic()) > 0:
            time.sleep(min(POLL_SECONDS, left))
            yield ModelWaiting()


def _interruptible(attempt: Callable[[], Iterator[LLMEvent]], first_sign: float | None = None) -> Iterator[LLMEvent]:
    arrived: queue.SimpleQueue[tuple[LLMEvent | None, BaseException | None]] = queue.SimpleQueue()
    abandoned = threading.Event()

    def read() -> None:
        # The last item always arrives, whatever fails, or the reader would wait forever.
        error: BaseException | None = None
        try:
            events = attempt()
            try:
                for event in events:
                    if abandoned.is_set():
                        break
                    arrived.put((event, None))
            finally:
                close = getattr(events, "close", None)
                if callable(close):
                    close()  # hangs up, so the provider stops generating
        except BaseException as exc:
            error = exc
        finally:
            arrived.put((None, error))

    threading.Thread(
        target=contextvars.copy_context().run, args=(read,), name="wright-model-request", daemon=True,
    ).start()
    silent_until = time.monotonic() + first_sign if first_sign is not None else None
    try:
        while True:
            try:
                event, error = arrived.get(timeout=POLL_SECONDS)
            except queue.Empty:
                if silent_until is not None and time.monotonic() >= silent_until:
                    raise NoAnswer(f"no sign of an answer for {first_sign:g} s") from None
                yield ModelWaiting()
                continue
            silent_until = None
            if error is not None:
                raise error
            if event is None:
                return
            yield event
    finally:
        # A read that is still blocked ends with the next piece or at the idle timeout.
        abandoned.set()


def _wait_before_retry(
    error: Exception, number: int, attempts: int, base_wait: float, max_wait: float,
) -> float | None:
    """Seconds until the next attempt; None when trying again cannot help."""
    if number >= attempts or not is_transient(error):
        return None
    if any(isinstance(item, ssl.SSLCertVerificationError) for item in error_chain(error)):
        return None
    # Each of these already took a full timeout or a whole reply; once more is enough.
    if number >= 2 and (is_silence(error) or isinstance(error, ReplyEnded)):
        return None
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    if headers.get("x-should-retry") == "false":
        return None
    asked = server_wait(headers)
    if asked is not None:
        return asked if asked <= MAX_SERVER_WAIT else None
    return min(base_wait * 2 ** (number - 1), max_wait) * random.uniform(1.0, 1.25)


def server_wait(headers: Any) -> float | None:
    """What ``Retry-After`` asks for, in seconds; None when it asks for nothing usable."""
    for name, scale in (("retry-after-ms", 1_000), ("retry-after", 1)):
        value = headers.get(name)
        if not value:
            continue
        try:
            seconds = float(value) / scale
        except ValueError:
            try:
                until = parsedate_to_datetime(value)
            except (TypeError, ValueError):
                continue
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
            seconds = (until - datetime.now(timezone.utc)).total_seconds()
        if 0 < seconds < float("inf"):
            return seconds
    return None


__all__ = ["FIRST_SIGN_SECONDS", "server_wait", "with_retries"]
