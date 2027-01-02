"""The reasoning effort a model uses when a request names none, where only the provider's documentation tells it.

What a provider's own model list says comes first. A name that is not here stays unknown: a guess would be shown
as a fact. What one provider does says nothing of another that serves the same model.
"""

from __future__ import annotations

from .model_names import normalize_model_name, snapshot_family

_BY_NAME: dict[str, dict[str, str]] = {
    # https://developers.openai.com/api/docs/guides/reasoning
    "openai": dict.fromkeys(("gpt-5.6", "gpt-6.1-sol", "gpt-6-sol", "gpt-6-luna"), "medium"),
    # https://platform.claude.com/docs/en/build-with-claude/effort
    "anthropic": dict.fromkeys(("claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6", "claude-haiku-5-5"), "medium"),
    # https://ai.google.dev/gemini-api/docs/thinking, and the "what's new" pages of 3.5 and 3.7
    "google": {
        **dict.fromkeys((
            "gemini-helium", "gemini-4-neon", "gemini-4-hydrogen", "gemini-3.1-pro-preview", "gemini-3-pro-preview",
            "gemini-3-flash-preview",
        ), "high"),
        **dict.fromkeys((
            "gemini-4-carbon", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash",
        ), "medium"),
        **dict.fromkeys(("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"), "minimal"),
    },
    # https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions
    "qwen": {
        **dict.fromkeys(("qwen4-max", "qwen4-35b-a3b"), "high"),
        **dict.fromkeys((
            "qwen3.8-max", "qwen3.8-max-0902", "qwen3.8-flash", "qwen3.8-omni-flash", "qwen3.8-27b",
            "qwen3.8-2.4t-a95b", "qwen3.6-flash",
        ), "xhigh"),
    },
}
# What the documentation says of every other model that takes a level.
_OTHERWISE = {
    "anthropic": "high",
    # https://docs.bigmodel.cn/api-reference: from GLM-5.2 on, which are those that take one.
    "zhipu": "max",
}


def documented_default_effort(provider_id: str, model: str) -> str:
    """The documented default of ``model`` at this provider, "" when it is not known."""
    name = snapshot_family(normalize_model_name(model))
    return _BY_NAME.get(provider_id, {}).get(name) or _OTHERWISE.get(provider_id, "")


__all__ = ["documented_default_effort"]
