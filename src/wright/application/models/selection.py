"""Point a copy of a model client at another model."""

from __future__ import annotations

from copy import copy

from ...domain.gateway.llm_gateway import ILLMProvider


def client_for_model(llm: ILLMProvider, model: str) -> ILLMProvider:
    """A copy of ``llm`` that uses ``model``; an empty name keeps the current one.

    The copy gets its own SDK client when the model belongs to another provider,
    so the original is never changed. Raises ``ValueError`` when the model
    cannot be reached.
    """
    client = copy(llm)
    if not model:
        return client
    retarget = getattr(client, "retarget", None)
    if callable(retarget):
        retarget(model)
    else:
        client.model = model
    return client


__all__ = ["client_for_model"]
