"""Provider-neutral model error text and transport choice."""

from __future__ import annotations

import re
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


def model_error_display(exception: BaseException, model: str) -> tuple[str, dict[str, str]]:
    """The stable code of a common model failure. Empty when the original text says it best."""
    code, params = error_display(exception)
    if code:
        return code, params
    message, codes = _provider_answer(exception)
    detail = _without_keys(" ".join(message.split()))[:300]
    status = getattr(exception, "status_code", None)
    if codes & _SHARING_LIMIT_CODES or (status is None and any(item in message for item in _SHARING_LIMIT_CODES)):
        return "error.chatgpt_limit", {"url": USAGE_URL}
    if status is None:
        if not _is_connection_error(exception):
            return "", {}
        cause = str(exception.__cause__ or "") or str(exception) or type(exception).__name__
        return "error.model_unreachable", {"model": model, "detail": _without_keys(cause)[:300]}
    if status == 401 or "invalid_api_key" in codes:
        return "error.key_refused", {"model": model}
    if status == 402 or codes & _USAGE_LIMIT_CODES or "credit balance" in message.lower():
        return "error.usage_limit", {"model": model, "detail": detail}
    if status == 429:
        return "error.rate_limited", {"model": model, "detail": detail}
    if "model_not_found" in codes or (status == 404 and "model" in message.lower()):
        return "error.model_unknown", {"model": model}
    return "", {}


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
