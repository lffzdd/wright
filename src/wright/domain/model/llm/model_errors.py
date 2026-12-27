"""Provider-neutral model error text and transport choice."""

from __future__ import annotations

import re
import time
from collections.abc import Iterator, Mapping
from urllib.parse import urlparse

from ....common.errors import error_display
from ...policy.memory.secrets import mask_secrets
from ..chatgpt import USAGE_URL

_SHARING_LIMIT_CODES = {
    "subscription_sharing_usage_limit_exceeded",
    "subscription_sharing_usage_unavailable",
}


_USAGE_LIMIT_CODES = {"insufficient_quota", "billing_hard_limit_reached", "usage_limit_reached"}
# Providers quote the refused key, whole or in part, in ways the general patterns do not cover.
_QUOTED_KEY = re.compile(
    r"\bsk-[^\s'\",}]+"
    r"|\bbearer\s+[^\s'\",}]+"
    r"|\b(?:(?:proxy-)?authorization|(?:x-)?api[ _-]?key(?: provided)?|token)\b['\"]?\s*[:=]\s*['\"]?(?:bearer\s+)?[^\s'\",}]{4,}",
    re.IGNORECASE,
)
# In an answer about the key itself, any longer word with a digit may be the key.
_KEY_LIKE = re.compile(r"(?<![\w*.-])(?=[\w*.-]*\d)[\w*.-]{8,}")


_RATE_CODES = {"rate_limit_exceeded", "rate_limit_error", "rate_limit_reached"}
_SERVER_CODES = {
    "server_error", "internal_server_error", "internal_error", "api_error", "overloaded_error", "overloaded",
    "server_is_overloaded", "server_overloaded", "service_unavailable", "slow_down", "timeout_error",
}
_FILTER_CODES = {"content_filter", "content_policy_violation"}
# OpenAI sends this with the code it also uses for malformed requests.
_FLAGGED = re.compile(r"flagged as potentially violating", re.IGNORECASE)
_CONTEXT_CODES = {"context_length_exceeded", "string_above_max_length", "request_too_large"}
# Providers have no common code for this one.
_CONTEXT_FULL = re.compile(
    r"context (?:length|window|size)|maximum context|(?:prompt|input|request)\b.{0,40}\btoo (?:long|large|many tokens)"
    r"|exceeds? .{0,40}\b(?:token|context)\b.{0,20}\blimit"
    r"|maximum prompt length|input token count|range of input length|reduce the length of the (?:messages|prompt|input)",
    re.IGNORECASE,
)
_IMAGE_INPUT = r"(?:image|vision|multi-?modal)\w*"
_NO_IMAGES = re.compile(
    rf"(?:not|n't) (?:currently )?(?:support|accept|have|allow|take)\w*\b[^.]{{0,40}}\b{_IMAGE_INPUT}"
    rf"|{_IMAGE_INPUT}\b[^.]{{0,40}}\b(?:not|n't) (?:currently )?(?:supported|accepted|allowed|available|enabled)"
    rf"|{_IMAGE_INPUT}\b[^.]{{0,40}}\bonly (?:supported|available)"
    rf"|no endpoints found that support {_IMAGE_INPUT}"
    r"|unknown variant [`'\"]?(?:image_url|input_image|image)\b[^.]*expected [`'\"]?text"
    r"|not a (?:multi-?modal|vision)\b",
    re.IGNORECASE,
)
# Where such an answer names the limit. Tried in order: the first form that fits counts.
_NAMED_LIMITS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"tokens?\b[^>]{0,20}> ([\d,]+) maximum",
    r"context limit: [\d,]+(?: \+ [\d,]+)? > ([\d,]+)",
    r"([\d,]+) maximum context length",
    r"available context size \(([\d,]+)",
    r"maximum number of (?:input )?tokens(?: allowed)?\D{0,5}([\d,]+)",
    r"input length should be \[\d+, ?([\d,]+)\]",
    r"maximum (?:context|prompt|input) length (?:is|of) ([\d,]+)",
    r"context (?:length|window|size|limit) (?:is|of) ([\d,]+)",
))
# Answers worth asking for again: a timeout, a lock, a limit that passes.
_TRANSIENT_STATUS = {408, 409, 429}


class ModelReplyError(RuntimeError):
    """The provider reported a failure inside its reply instead of as an HTTP status."""

    def __init__(self, message: str, error: object = None) -> None:
        super().__init__(message)
        self.body = {"error": error} if isinstance(error, dict) else None


class ReplyEnded(RuntimeError):
    """The connection closed, or what came was no model reply, before anything usable arrived."""


class NoAnswer(RuntimeError):
    """The server took the request and did not even begin to answer in the usual time."""


class ReplyInterrupted(RuntimeError):
    """The connection failed after a part of the reply had arrived."""


def error_chain(exception: BaseException | None) -> Iterator[BaseException]:
    """``exception`` and the errors it came from, outermost first."""
    seen: set[int] = set()
    while exception is not None and id(exception) not in seen:
        seen.add(id(exception))
        yield exception
        exception = exception.__cause__ or exception.__context__


def is_silence(exception: BaseException) -> bool:
    """The connection stood, but nothing came for as long as a request waits."""
    return isinstance(exception, NoAnswer) or any(type(item).__name__ == "ReadTimeout" for item in error_chain(exception))


def is_transient(exception: BaseException) -> bool:
    """Whether the same request may well succeed a moment later."""
    if isinstance(exception, (NoAnswer, ReplyEnded, ReplyInterrupted)) or _is_connection_error(exception):
        return True
    _message, codes = _provider_answer(exception)
    if codes & (_USAGE_LIMIT_CODES | _SHARING_LIMIT_CODES):
        return False
    status = getattr(exception, "status_code", None)
    if isinstance(status, int) and (status in _TRANSIENT_STATUS or status >= 500):
        return True
    return bool(codes & (_RATE_CODES | _SERVER_CODES))


def _without_keys(text: str, *, about_key: bool = False) -> str:
    text = _QUOTED_KEY.sub("[redacted]", mask_secrets(text))
    return _KEY_LIKE.sub("[redacted]", text) if about_key else text


def _provider_answer(exception: BaseException) -> tuple[str, set[str]]:
    """The provider's own message, and the codes it gave the error."""
    message, codes = "", set()
    body = getattr(exception, "body", None)
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict):
            message = str(error.get("message") or "")
            codes = {str(error[name]) for name in ("code", "type") if error.get(name)}
        elif isinstance(error, str):
            message = error
    return message or str(getattr(exception, "message", "") or exception), codes


def _is_connection_error(exception: BaseException) -> bool:
    return any(cls.__name__ in {"APIConnectionError", "TransportError"} for cls in type(exception).__mro__)


def describe_model_error(exception: BaseException) -> str:
    """One readable line for a failed model request, safe to show to people.

    SDK errors carry a dict body whose repr is noisy; prefer the provider's
    own message and the HTTP status when they exist. Keys are masked.
    """
    return _without_keys(_describe(exception))[:2_000]


def _describe(exception: BaseException) -> str:
    status_code = getattr(exception, "status_code", None)
    if status_code is not None:
        message, codes = _provider_answer(exception)
        if codes & _SHARING_LIMIT_CODES:
            return f"ChatGPT plan usage limit reached. Review usage at {USAGE_URL}"
        message = _without_keys(message, about_key=status_code == 401)
        return f"Model request failed (HTTP {status_code}): {message}"
    if _is_connection_error(exception):
        return f"Could not reach the model endpoint: {exception}"
    text = str(exception) or type(exception).__name__
    if any(code in text for code in _SHARING_LIMIT_CODES):
        return f"ChatGPT plan usage limit reached. Review usage at {USAGE_URL}"
    return f"{type(exception).__name__}: {text}"


def model_error_detail(exception: BaseException) -> str:
    """The cause in the provider's or the network's own words, short and without keys."""
    message = _provider_answer(exception)[0]
    if _is_connection_error(exception):
        message = str(exception.__cause__ or "") or message
    status = getattr(exception, "status_code", None)
    text = _without_keys(" ".join(message.split()), about_key=status == 401)[:300]
    return f"HTTP {status}: {text}" if isinstance(status, int) and status >= 400 else text


def model_error_display(exception: BaseException, model: str) -> tuple[str, dict[str, str]]:
    """The stable code of a common model failure. Empty when the original text says it best."""
    code, params = error_display(exception)
    if code:
        return code, params
    message, codes = _provider_answer(exception)
    detail = _without_keys(" ".join(message.split()))[:300]
    status = getattr(exception, "status_code", None)
    if codes & _SHARING_LIMIT_CODES or (status is None and any(item in message for item in _SHARING_LIMIT_CODES)):
        return "error.chatgpt_limit", {"url": USAGE_URL, **_reset_time(exception)}
    if isinstance(exception, ReplyInterrupted):
        return "error.reply_cut", {"model": model}
    if isinstance(exception, ReplyEnded):
        return "error.reply_unreadable", {"model": model}
    if is_silence(exception):
        return "error.model_silent", {"model": model}
    if status is None and _is_connection_error(exception):
        return "error.model_unreachable", {"model": model, "detail": model_error_detail(exception)}
    if status is None and not codes:
        return "", {}
    if status == 401 or "invalid_api_key" in codes:
        return "error.key_refused", {"model": model}
    named = {"model": model, "detail": detail}
    if status == 402 or codes & _USAGE_LIMIT_CODES or "credit balance" in message.lower():
        return "error.usage_limit", {**named, **_reset_time(exception)}
    if status == 429 or codes & _RATE_CODES:
        return "error.rate_limited", named
    if "model_not_found" in codes or (status == 404 and "model" in message.lower()):
        return "error.model_unknown", {"model": model}
    if codes & _CONTEXT_CODES or status == 413 or (status in {400, 422, None} and _CONTEXT_FULL.search(message)):
        return "error.context_full", named
    if codes & _FILTER_CODES or _FLAGGED.search(message):
        return "error.model_refused", {"model": model}
    if status == 403:
        return "error.model_denied", named
    if codes & _SERVER_CODES or (isinstance(status, int) and status >= 500):
        return "error.model_server", {"model": model, "detail": model_error_detail(exception)}
    return "error.request_refused", {"model": model, "detail": model_error_detail(exception)}


def _reset_time(exception: BaseException) -> dict[str, str]:
    """``resets_at`` in seconds since the epoch, when the provider says when a used-up limit starts anew."""
    body = getattr(exception, "body", None)
    error = body.get("error", body) if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return {}
    at, wait = error.get("resets_at"), error.get("resets_in_seconds")
    if isinstance(at, (int, float)) and at > 0:
        return {"resets_at": str(int(at))}
    return {"resets_at": str(int(time.time() + wait))} if isinstance(wait, (int, float)) and wait > 0 else {}


def limit_reset_at(params: Mapping[str, str]) -> float | None:
    """The time :func:`model_error_display` found for a used-up limit."""
    try:
        return float(params["resets_at"])
    except (KeyError, ValueError):
        return None


def is_context_full(exception: BaseException) -> bool:
    """The provider refused the request because the conversation is too long for the model."""
    return model_error_display(exception, "")[0] == "error.context_full"


def takes_no_images(exception: BaseException) -> bool:
    """The provider refused the request because the model cannot see images at all, not because of one image."""
    if getattr(exception, "status_code", None) not in {400, 404, 415, 422, 501}:
        return False
    return bool(_NO_IMAGES.search(" ".join(_provider_answer(exception)[0].split())))


def reported_context_limit(exception: BaseException) -> int | None:
    """The model's limit in tokens, when the provider's refusal names it."""
    message = " ".join(_provider_answer(exception)[0].split())
    for pattern in _NAMED_LIMITS:
        found = pattern.search(message)
        if found:
            return int(found[1].replace(",", "")) or None
    return None


def resolve_transport(base_url: str, requested: str | None) -> str:
    """Resolve automatic transport without speculative duplicate API calls."""
    choice = (requested or "auto").strip().lower()
    if choice not in {"auto", "chat", "responses", "messages"}:
        raise ValueError("WRIGHT_LLM_TRANSPORT must be auto, chat, responses, or messages")
    if choice != "auto":
        return choice
    host = urlparse(base_url).hostname
    if host == "api.openai.com":
        return "responses"
    return "messages" if host == "api.anthropic.com" else "chat"
