"""Provider-neutral model error text and transport choice."""

from __future__ import annotations

from urllib.parse import urlparse

from ..chatgpt import USAGE_URL

_SHARING_LIMIT_CODES = {
    "subscription_sharing_usage_limit_exceeded",
    "subscription_sharing_usage_unavailable",
}


def describe_model_error(exception: BaseException) -> str:
    """One readable line for a failed model request, safe to show to people.

    SDK errors carry a dict body whose repr is noisy; prefer the provider's
    own message and the HTTP status when they exist.
    """
    status_code = getattr(exception, "status_code", None)
    if status_code is not None:
        message = ""
        code = ""
        body = getattr(exception, "body", None)
        if isinstance(body, dict):
            error = body.get("error", body)
            if isinstance(error, dict):
                message = str(error.get("message") or "")
                code = str(error.get("code") or "")
            elif isinstance(error, str):
                message = error
        message = message or str(getattr(exception, "message", "") or exception)
        if code in _SHARING_LIMIT_CODES:
            return (
                f"ChatGPT plan usage limit reached. Review usage at {USAGE_URL}"
            )[:2_000]
        return f"Model request failed (HTTP {status_code}): {message}"[:2_000]
    if any(cls.__name__ == "APIConnectionError" for cls in type(exception).__mro__):
        return f"Could not reach the model endpoint: {exception}"[:2_000]
    text = str(exception) or type(exception).__name__
    if any(code in text for code in _SHARING_LIMIT_CODES):
        return f"ChatGPT plan usage limit reached. Review usage at {USAGE_URL}"[:2_000]
    return f"{type(exception).__name__}: {text}"[:2_000]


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
