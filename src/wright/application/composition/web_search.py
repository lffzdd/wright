"""Which web search a session has: one with a key of its own, or OpenAI's through the ChatGPT sign-in."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from ...domain.model.llm.catalog import small_model_name
from ...domain.model.tool_definition import Tool
from ...infrastructure.llm.usage_ledger import UsageLedger
from ...infrastructure.tools.hosted_search import (
    NAME,
    HostedSearch,
    SearchUse,
    build_hosted_search_tool,
)
from ...infrastructure.tools.web_search import optional_web_search_tools
from .settings import chatgpt_service, monthly_model_budget, usage_ledger


def web_search_tools(chosen: str) -> list[Tool]:
    """``chosen`` is ``tools.web_search``. A key somebody entered for searching comes before the sign-in."""
    if chosen != NAME and (found := optional_web_search_tools(provider=chosen)):
        return found
    if chosen not in {"auto", NAME} or not chatgpt_service().sharing_enabled():
        return []
    model = small_model_name(NAME)
    return [build_hosted_search_tool(HostedSearch(
        model, chatgpt_service().access_token, lambda session_id: _account(usage_ledger(), model, session_id),
    ))]


@contextmanager
def _account(ledger: UsageLedger, model: str, session_id: str) -> Iterator[SearchUse]:
    """The plan pays for it, so it costs nothing, but its tokens show in the usage."""
    entry = ledger.begin(
        monthly_model_budget(), 0.0, session_id=session_id, model=model, provider=NAME, billing="plan",
    )
    use = SearchUse()
    try:
        yield use
    finally:
        ledger.settle(
            entry, 0.0, use.input_tokens + use.output_tokens, input_tokens=use.input_tokens, output_tokens=use.output_tokens,
        )


__all__ = ["web_search_tools"]
