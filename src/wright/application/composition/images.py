"""Connects generate_image to the settings, the provider keys and the usage ledger."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ...common.errors import coded
from ...domain.gateway.credentials import CredentialError
from ...domain.model.llm.pricing import PriceBook
from ...domain.model.tool_definition import Tool
from ...infrastructure.llm.image_api import ImageError, ImageModel, ImageReply
from ...infrastructure.llm.image_cli import CLI_MODELS, CliImageModel
from ...infrastructure.llm.usage_ledger import BudgetExceeded, UsageLedger
from ...infrastructure.tools.image_tool import build_image_tool
from ..models.directory import ModelDirectory
from .settings import (
    model_directory,
    monthly_model_budget,
    settings_service,
    usage_ledger,
)


def chosen_image_model(project_root: Path | None, directory: ModelDirectory | None = None) -> ImageModel | CliImageModel:
    """The model of ``images.model`` with its endpoint and key. Raises ImageError when it cannot be used."""
    images = settings_service(project_root).load().images
    provider_id, _, model = images.model.strip().partition("/")
    if not provider_id or not model:
        raise coded(
            ImageError("No image model is chosen. The user can choose one in Settings > Models > Image model"),
            "error.image_model_missing",
        )
    if images.model.strip() in CLI_MODELS:
        return CliImageModel(images.model.strip())
    directory = directory or model_directory()
    try:
        key = directory.api_key(provider_id)
        provider = directory.registry().get(provider_id)
    except CredentialError as exc:
        raise coded(ImageError(f"The image model cannot be used: {exc}"), "error.image_model_unready", reason=exc) from exc
    return ImageModel(images.model.strip(), provider.id, provider.name, model, str(provider.base_url), key, images.quality)


def account_for(ledger: UsageLedger, prices: PriceBook | None, budget: Callable[[], int]):
    """Each request goes into the usage ledger; with a monthly budget, only what is known to cost nothing is sent."""

    @contextmanager
    def account(model: ImageModel | CliImageModel, session_id: str) -> Iterator[dict[str, Any]]:
        plan = isinstance(model, CliImageModel)
        price = prices.price_for(model.model, provider=model.provider) if prices is not None and not plan else None
        free = price is not None and not price.input and not price.output
        billing = "plan" if plan else "key" if model.api_key else "free"
        try:
            identity = ledger.begin(
                budget(), 0.0 if plan or free else None, session_id=session_id, model=model.model, provider=model.provider,
                billing=billing,
            )
        except BudgetExceeded as exc:
            raise coded(
                ImageError(f"{exc}. A monthly budget is set, and what an image costs is not known beforehand"), "error.image_budget",
            ) from exc
        entry: dict[str, Any] = {}
        try:
            yield entry
        finally:
            reply = entry.get("reply")
            sent, made = (reply.input_tokens, reply.output_tokens) if isinstance(reply, ImageReply) else (0, 0)
            cost = None
            if free or billing != "key" or reply is None:
                cost = 0.0
            elif prices is not None and made:
                cost = prices.cost(model.model, sent, made, 0)
            ledger.settle(identity, cost, sent + made, input_tokens=sent, output_tokens=made)

    return account


def image_tool(project_root: Path | None, prices: PriceBook | None) -> Tool:
    return build_image_tool(
        lambda: chosen_image_model(project_root), account_for(usage_ledger(), prices, monthly_model_budget),
    )


__all__ = ["account_for", "chosen_image_model", "image_tool"]
