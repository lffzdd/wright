"""One answer to "which models can I use?" for settings, pickers and new sessions.

Providers come from the user's provider file, credentials from the environment
or a ChatGPT sign-in, model names from the built-in table and from the lists
last fetched from each provider. Fetching only happens in ``refresh`` and
``refresh_stale``, so building a view never waits on the network.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

from ...core.logger import get_logger
from ...domain.gateway.credentials import (
    API_KEY,
    NO_CREDENTIAL,
    CredentialError,
    CredentialSource,
)
from ...domain.gateway.provider_config import (
    ModelListCache,
    ModelLister,
    ModelListError,
    ModelMetadataCache,
    ModelMetadataFetcher,
)
from ...domain.model.llm.catalog import (
    ModelCatalog,
    ModelRouteError,
    ModelRouter,
    parse_context_entry,
)
from ...domain.model.llm.image_models import image_qualities
from ...domain.model.llm.metadata import (
    MetadataCatalog,
    ModelCapability,
    ModelMetadata,
    SortableModel,
    is_dated_snapshot,
    merge_metadata,
    sort_provider_models,
)
from ...domain.model.llm.pricing import (
    ModelPrice,
    PriceBook,
    PriceError,
    parse_price_entry,
)
from ...domain.model.llm.providers import (
    MODEL_KINDS,
    PROVIDER_TEMPLATES,
    ListedModels,
    ProviderConfigError,
    ProviderRegistry,
    ProviderSpec,
    model_kind,
)
from ...domain.model.settings import LlmSettings
from .providers import ProviderConfigService

logger = get_logger(__name__)
# Providers without built-in presets offer this many of their listed models.
_LISTED_CHOICES = 30
# Newer live models auto-promoted ahead of built-in presets in the default picker.
_NEW_AUTO_CHOICES = 3
# One background refresh per process at a time, whichever directory starts it.
_background = threading.Lock()


def price_book(entries: tuple[str, ...]) -> PriceBook:
    """Built-in list prices plus llm.prices; a malformed entry is skipped (settings warn about it)."""
    return PriceBook(_price_overrides(entries))


def _price_overrides(entries: tuple[str, ...]) -> dict[str, ModelPrice]:
    overrides: dict[str, ModelPrice] = {}
    for entry in entries:
        try:
            name, price = parse_price_entry(entry)
        except PriceError:
            continue
        overrides[name] = price
    return overrides


def context_overrides(entries: tuple[str, ...]) -> dict[str, int]:
    overrides: dict[str, int] = {}
    for entry in entries:
        try:
            name, tokens = parse_context_entry(entry)
        except ValueError as exc:
            logger.warning("Ignored llm.context_limits entry: %s", exc)
            continue
        overrides[name] = tokens
    return overrides


def _price(price: ModelPrice | None) -> dict[str, float | None] | None:
    if price is None:
        return None
    return {"input": price.input, "output": price.output, "cache_read": price.cache_read}


def _reported_metadata(listed: ListedModels | None, name: str) -> ModelMetadata | None:
    if listed is None:
        return None
    meta = listed.metadata.get(name)
    if meta is None and listed.metadata:
        lower = name.lower()
        meta = next((item for key, item in listed.metadata.items() if key.lower() == lower), None)
    window = listed.context_windows.get(name)
    if window is None and listed.context_windows:
        lower = name.lower()
        window = next((tokens for key, tokens in listed.context_windows.items() if key.lower() == lower), None)
    if meta is None and window is None:
        return None
    return merge_metadata(ModelMetadata(context_window=window) if window else None, meta)


class ModelDirectory:
    def __init__(
        self,
        providers: ProviderConfigService,
        credentials: CredentialSource,
        cache: ModelListCache,
        lister: ModelLister | None = None,
        *,
        catalog: ModelCatalog | None = None,
        metadata_cache: ModelMetadataCache | None = None,
        metadata_fetcher: ModelMetadataFetcher | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.providers = providers
        self.credentials = credentials
        self.cache = cache
        self.lister = lister
        self.catalog = catalog or ModelCatalog()
        self.metadata_cache = metadata_cache
        self.metadata_fetcher = metadata_fetcher
        self._clock = clock

    def registry(self) -> ProviderRegistry:
        """Raises ProviderConfigError when the provider file is unusable."""
        return self.providers.registry()

    def _metadata_catalog(self) -> MetadataCatalog:
        snapshot = self.metadata_cache.load() if self.metadata_cache is not None else None
        return MetadataCatalog(snapshot)

    def router(
        self,
        llm: LlmSettings,
        registry: ProviderRegistry | None = None,
        *,
        metadata: MetadataCatalog | None = None,
    ) -> ModelRouter:
        registry = registry or self.registry()
        return ModelRouter(
            registry,
            self.credentials,
            catalog=self.catalog,
            context_limit=llm.context_limit,
            context_overrides=context_overrides(llm.context_limits),
            listed=self._listed(registry),
            disabled=llm.disabled_models,
            listed_context=self._listed_context(registry),
            metadata=metadata if metadata is not None else self._metadata_catalog(),
            listed_capabilities=self._listed_capabilities(registry),
            listed_metadata=self._listed_metadata(registry),
        )

    def price_book(self, llm: LlmSettings, registry: ProviderRegistry | None = None) -> PriceBook:
        """User llm.prices, then live provider & public metadata prices, then built-in fallback."""
        snapshot = self.metadata_cache.load() if self.metadata_cache is not None else None
        dynamic_providers: dict[str, dict[str, ModelPrice]] = {}
        dynamic_models: dict[str, ModelPrice] = {}
        if snapshot is not None:
            for provider_id, table in snapshot.providers.items():
                prices = {name: item.price for name, item in table.items() if item.price is not None}
                if prices:
                    dynamic_providers[provider_id] = prices
            dynamic_models = {name: item.price for name, item in snapshot.models.items() if item.price is not None}
        if registry is None:
            try:
                registry = self.registry()
            except ProviderConfigError:
                registry = ProviderRegistry()
        for provider in registry.providers:
            listed = self.cache.load(provider.id)
            if listed is None or not listed.metadata:
                continue
            reported = {name: item.price for name, item in listed.metadata.items() if item.price is not None}
            if reported:
                bucket = dynamic_providers.setdefault(provider.id, {})
                bucket.update(reported)
        return PriceBook(
            _price_overrides(llm.prices),
            dynamic_providers=dynamic_providers,
            dynamic_models=dynamic_models,
        )

    def choices(self, llm: LlmSettings) -> tuple[str, ...]:
        """Models every picker offers: the one answer settings, composers and /model share.

        ``llm.models`` when set, else usable live models / presets of ready providers;
        either way only models that can be routed now.
        """
        try:
            registry = self.registry()
        except ProviderConfigError:
            return ()
        metadata = self._metadata_catalog()
        router = self.router(llm, registry, metadata=metadata)
        prices = self.price_book(llm, registry)
        return self._selectable(router, llm.models, self._refused(router, registry), metadata, prices)

    def _selectable(
        self,
        router: ModelRouter,
        configured: tuple[str, ...],
        refused: set[str],
        metadata: MetadataCatalog,
        prices: PriceBook,
    ) -> tuple[str, ...]:
        """Candidates whose provider is ready and accepts its credential and that are not disabled."""
        offered = []
        candidates = configured or self._automatic(router, metadata, prices)
        for ref in candidates:
            try:
                provider, model = router.resolve(ref)
            except ModelRouteError:
                continue
            if provider.id in refused or router.state(provider).status != "ready":
                continue
            if router.model_enabled(provider.id, model):
                offered.append(ref)
        return tuple(dict.fromkeys(offered))

    @staticmethod
    def _enabled(router: ModelRouter, ref: str) -> bool:
        try:
            provider, name = router.resolve(ref)
        except ModelRouteError:
            return True
        return router.model_enabled(provider.id, name)

    def _automatic(
        self,
        router: ModelRouter,
        metadata: MetadataCatalog,
        prices: PriceBook,
    ) -> tuple[str, ...]:
        """What is offered when llm.models is empty: only usable models of ready providers."""
        with_presets = {model.provider for model in self.catalog.models() if model.preset}
        offered: list[str] = []
        for provider in router.ready():
            cached = self.cache.load(provider.id)
            has_live = cached is not None and bool(cached.models)
            rows = self._provider_rows(provider, router, metadata, prices, cached)
            manual_refs = [row["ref"] for row in rows if row["source"] == "manual"]
            if not has_live:
                if provider.id in with_presets:
                    offered.extend(row["ref"] for row in rows if row["preset"])
                offered.extend(manual_refs)
                continue
            if provider.id in with_presets:
                preset_indices = [idx for idx, row in enumerate(rows) if row["preset"]]
                if preset_indices:
                    first_preset = preset_indices[0]
                    # Promote genuinely newer tool-capable models (e.g. a newly released flagship)
                    # ahead of built-in presets, while keeping non-tool image/audio models out.
                    newer = [
                        row["ref"]
                        for row in rows[:first_preset]
                        if row["source"] == "listed"
                        and row["_tool_capable"]
                        and not is_dated_snapshot(row["name"])
                    ][:_NEW_AUTO_CHOICES]
                    offered.extend(newer)
                    offered.extend(rows[idx]["ref"] for idx in preset_indices)
                    offered.extend(manual_refs)
                else:
                    offered.extend(manual_refs)
                    offered.extend(
                        [row["ref"] for row in rows if row["source"] != "manual" and row["_tool_capable"]][:_LISTED_CHOICES]
                    )
            else:
                offered.extend(manual_refs)
                offered.extend([row["ref"] for row in rows if row["source"] != "manual"][:_LISTED_CHOICES])
        return tuple(dict.fromkeys(offered))

    def _refused(self, router: ModelRouter, registry: ProviderRegistry) -> set[str]:
        """Ready providers whose last model-list fetch turned down the credential in use now."""
        refused = set()
        for provider in registry.providers:
            state = router.state(provider)
            listed = self.cache.load(provider.id)
            kind = state.credential.kind if state.credential is not None else None
            if state.status == "ready" and listed is not None and listed.refuses(kind):
                refused.add(provider.id)
        return refused

    def refresh_metadata(self) -> bool:
        """Check the public metadata catalog (ETag-revalidated) and update the local cache."""
        if self.metadata_fetcher is None or self.metadata_cache is None:
            return False
        previous = self.metadata_cache.load()
        etag = previous.etag if previous is not None else ""
        result = self.metadata_fetcher.fetch(etag=etag)
        if result.status == "updated" and result.snapshot is not None:
            self.metadata_cache.save(replace(result.snapshot, fetched_at=self._clock()))
            return True
        if result.status == "not_modified" and previous is not None:
            self.metadata_cache.save(replace(previous, fetched_at=self._clock()))
            return True
        if result.error:
            logger.warning("Could not refresh public model metadata: %s", result.error)
        return False

    def refresh(self, provider_id: str, *, refresh_metadata: bool = True) -> ListedModels:
        """Fetch one provider's model list now and keep it; a failure keeps the old list."""
        registry = self.registry()
        provider = registry.get(provider_id)
        if provider is None:
            raise ProviderConfigError(f"no provider {provider_id}")
        previous = self.cache.load(provider_id)
        kept = previous.models if previous is not None else ()
        others = {
            kind: getattr(previous, kind) if previous is not None else () for kind in MODEL_KINDS if kind != "chat"
        }
        router = self.router(LlmSettings(), registry)
        state = router.state(provider)
        error = ""
        refused = False
        models = kept
        windows = dict(previous.context_windows) if previous is not None else {}
        meta = dict(previous.metadata) if previous is not None else {}
        fetched_ok = False
        if self.lister is None:
            error = "model lists cannot be fetched here"
        elif state.status != "ready" or state.credential is None:
            error = {
                "disabled": f"{provider.name} is switched off",
                "needs_base_url": f"{provider.name} needs its endpoint",
            }.get(state.status, f"Set {provider.key_env} first")
        else:
            try:
                secret = self.credentials.secret(provider, state.credential)
                protocol = router.protocol(provider, state.credential)
                fetched = self.lister.list_models(provider, api_key=secret or "unused", protocol=protocol)
                told = getattr(fetched, "kinds", {})
                kinds = {name: told.get(name) or model_kind(name) for name in fetched}
                models = tuple(name for name in fetched if kinds[name] == "chat")
                others = {kind: tuple(name for name in fetched if kinds[name] == kind) for kind in others}
                reported = getattr(fetched, "context_windows", {})
                windows = {name: reported[name] for name in models if name in reported}
                reported_meta = getattr(fetched, "metadata", {})
                meta = {name: reported_meta[name] for name in models if name in reported_meta}
                fetched_ok = True
            except CredentialError as exc:
                error = str(exc)
            except ModelListError as exc:
                error = str(exc)
                refused = exc.refused
        used = state.credential.kind if state.credential is not None else ""
        listed = ListedModels(
            tuple(models), self._clock(), error, used, refused, context_windows=windows, metadata=meta, **others,
        )
        self.cache.save(provider_id, listed)
        if refresh_metadata and fetched_ok:
            self.refresh_metadata()
        return listed

    def api_key(self, provider_id: str) -> str:
        """The key a non-chat caller, such as an embedding API, sends to this provider.

        A sign-in only stands in for chat, so it is refused here. Raises CredentialError.
        """
        try:
            registry = self.registry()
        except ProviderConfigError as exc:
            raise CredentialError(str(exc)) from exc
        provider = registry.get(provider_id)
        if provider is None:
            raise CredentialError(f"add the {provider_id} provider in Settings > Models")
        state = self.router(LlmSettings(), registry).state(provider)
        if state.status == "disabled":
            raise CredentialError(f"{provider.name} is switched off in Settings > Models")
        if state.status == "needs_base_url":
            raise CredentialError(f"{provider.name} needs its endpoint in Settings > Models")
        credential = state.credential
        if credential is None or credential.kind not in {API_KEY, NO_CREDENTIAL}:
            raise CredentialError(f"Set {provider.key_env} to use {provider.name}")
        return self.credentials.secret(provider, credential)

    def add_provider(self, body: Mapping[str, Any]) -> ProviderSpec:
        """Add a provider; one that is ready at once (no key, or its key already set) is listed now."""
        provider = self.providers.add(body)
        self._list_if_ready(provider)
        return provider

    def update_provider(self, provider_id: str, changes: Mapping[str, Any]) -> ProviderSpec:
        """Change a provider; a new endpoint or switching it on lists its models again."""
        provider = self.providers.update(provider_id, changes)
        if "base_url" in changes or changes.get("enabled") is True:
            self._list_if_ready(provider)
        return provider

    def _list_if_ready(self, provider: ProviderSpec) -> None:
        if self.lister is None:
            return
        if self.router(LlmSettings()).state(provider).status == "ready":
            self.refresh(provider.id)

    def _metadata_stale(self, llm: LlmSettings) -> bool:
        hours = llm.model_list_refresh_hours
        if hours <= 0 or self.metadata_fetcher is None or self.metadata_cache is None:
            return False
        cached = self.metadata_cache.load()
        oldest = self._clock() - hours * 3600
        return cached is None or cached.fetched_at < oldest

    def _has_ready_providers(self, llm: LlmSettings) -> bool:
        try:
            return bool(self.router(llm).ready())
        except ProviderConfigError:
            return False

    def stale(self, llm: LlmSettings) -> tuple[str, ...]:
        """Ready providers whose list is missing or older than llm.model_list_refresh_hours."""
        hours = llm.model_list_refresh_hours
        if hours <= 0 or self.lister is None:
            return ()
        try:
            router = self.router(llm)
        except ProviderConfigError:
            return ()
        oldest = self._clock() - hours * 3600
        stale = []
        for provider in router.ready():
            listed = self.cache.load(provider.id)
            if listed is None or listed.fetched_at < oldest:
                stale.append(provider.id)
        return tuple(stale)

    def refresh_stale(self, llm: LlmSettings) -> dict[str, ListedModels]:
        """Fetch every stale list and refresh public metadata at most once."""
        refreshed = {}
        for provider_id in self.stale(llm):
            try:
                refreshed[provider_id] = self.refresh(provider_id, refresh_metadata=False)
            except ProviderConfigError as exc:
                logger.warning("Could not refresh the model list of %s: %s", provider_id, exc)
        if refreshed or (self._has_ready_providers(llm) and self._metadata_stale(llm)):
            self.refresh_metadata()
        return refreshed

    def refresh_stale_in_background(self, llm: LlmSettings) -> threading.Thread | None:
        """Start ``refresh_stale`` on a daemon thread; None when nothing is stale or one is running."""
        needs_refresh = bool(self.stale(llm)) or (self._has_ready_providers(llm) and self._metadata_stale(llm))
        if not needs_refresh or not _background.acquire(blocking=False):
            return None

        def run() -> None:
            try:
                self.refresh_stale(llm)
            except Exception:
                logger.exception("Background model list refresh failed")
            finally:
                _background.release()

        thread = threading.Thread(target=run, name="wright-model-lists", daemon=True)
        thread.start()
        return thread

    def _provider_rows(
        self,
        provider: ProviderSpec,
        router: ModelRouter,
        metadata: MetadataCatalog,
        prices: PriceBook,
        cached: ListedModels | None,
    ) -> list[dict[str, Any]]:
        has_live = cached is not None and bool(cached.models)
        manual_lower = {name.lower() for name in provider.manual_models}
        if has_live:
            names = list(router.listed(provider.id))
        else:
            seen: dict[str, str] = {}
            for item in self.catalog.models():
                if item.provider == provider.id:
                    seen.setdefault(item.name.lower(), item.name)
            for name in _manual(provider, "chat"):
                seen.setdefault(name.lower(), name)
            names = list(seen.values())

        protocol = router.protocol(provider, router.state(provider).credential)
        sortable: list[tuple[SortableModel, dict[str, Any]]] = []
        for name in names:
            ref = router.display_ref(provider.id, name)
            known = self.catalog.model(name)
            owns_catalog = known is not None and known.provider == provider.id and known.name.lower() == name.lower()
            reported_meta = _reported_metadata(cached, name)
            live_meta = metadata.lookup(name, provider=provider.id)
            catalog_meta = (
                ModelMetadata(context_window=known.context_window, capabilities=known.capabilities)
                if known is not None else None
            )
            merged = merge_metadata(reported_meta, live_meta, catalog_meta)
            # Same precedence as ModelRouter.context_limit(): user override > provider reported > live metadata > catalog.
            context_window = router.context_override(ref) or merged.context_window
            price_obj = prices.price_for(name, provider=provider.id)
            tool_capable = merged.capabilities is None or "tools" in merged.capabilities
            efforts, default_effort = router.efforts(provider, name, protocol)
            row = {
                "ref": ref,
                "name": name,
                "provider": provider.id,
                "context_window": context_window,
                "preset": bool(owns_catalog and known.preset),
                "price": _price(price_obj),
                "capabilities": list(merged.capabilities) if merged.capabilities is not None else [],
                "source": "manual" if name.lower() in manual_lower else ("listed" if has_live else "catalog"),
                "enabled": router.model_enabled(provider.id, name),
                "efforts": list(efforts),
                "default_effort": default_effort,
                "_tool_capable": tool_capable,
            }
            sortable.append((
                SortableModel(
                    name=name,
                    release_date=merged.release_date,
                    input_price=price_obj.input if price_obj is not None else None,
                ),
                row,
            ))
        if has_live or not metadata.empty:
            return sort_provider_models(sortable)
        return [row for _, row in sortable]

    def overview(self, llm: LlmSettings, environ: Mapping[str, str]) -> dict[str, Any]:
        """Providers with their state, usable models, templates and routing problems.

        Only whether a key is set, never the key.
        """
        config_error = None
        try:
            registry = self.registry()
        except ProviderConfigError as exc:
            config_error = str(exc)
            registry = ProviderRegistry()
        metadata = self._metadata_catalog()
        router = self.router(llm, registry, metadata=metadata)
        prices = self.price_book(llm, registry)
        providers = []
        refused_ids = self._refused(router, registry)
        cached_by_provider: dict[str, ListedModels | None] = {}
        for provider in registry.providers:
            state = router.state(provider)
            listed = self.cache.load(provider.id)
            cached_by_provider[provider.id] = listed
            refused = provider.id in refused_ids
            providers.append({
                **provider.as_dict(),
                # key_refused is only shown here; routing still treats the provider as ready.
                "status": "key_refused" if refused else state.status,
                "credential": state.credential.kind if state.credential is not None else None,
                "key_set": bool(provider.key_env and (environ.get(provider.key_env) or "").strip()),
                "protocol_in_use": router.protocol(provider, state.credential),
                "listed": None if listed is None else {
                    "count": len(listed.models),
                    "fetched_at": listed.fetched_at,
                    "error": listed.error or None,
                },
            })
        models = []
        ids = registry.ids()
        for provider in registry.providers:
            rows = self._provider_rows(provider, router, metadata, prices, cached_by_provider[provider.id])
            for row in rows:
                row.pop("_tool_capable", None)
                models.append(row)
        problems: dict[str, str] = {}
        assignments = {
            "llm.model": llm.model, "llm.memory_model": llm.memory_model, "llm.fast_model": llm.fast_model,
            "llm.plan_model": llm.plan_model, "llm.fallback_model": llm.fallback_model,
        }
        for key, name in assignments.items():
            if not name:
                continue
            try:
                provider, model = router.resolve(name)
                # route() rejects disabled models and unready providers before reading credentials.
                if not router.model_enabled(provider.id, model) or router.state(provider).status != "ready":
                    router.route(name)
            except ModelRouteError as exc:
                problems[key] = str(exc)
                continue
            if provider.id in refused_ids:
                problems[key] = f"{provider.name} refused its credential; fix it under Connection ({name})"
        # The automatic list as the model-menu editor shows it: disabled models left out.
        automatic_choices = () if config_error else tuple(
            ref for ref in self._automatic(router, metadata, prices) if self._enabled(router, ref)
        )
        role_choices = self._selectable(router, llm.models, refused_ids, metadata, prices) if not config_error else ()
        # Models that do not chat, always as provider/model: chat routing does not list them.
        others: dict[str, list[str]] = {kind: [] for kind in MODEL_KINDS if kind != "chat"}
        for provider in registry.providers:
            if provider.id in refused_ids or router.state(provider).status != "ready":
                continue
            listed = cached_by_provider[provider.id]
            for kind, refs in others.items():
                found = getattr(listed, kind) if listed is not None else ()
                names = {name.lower(): name for name in (*found, *_manual(provider, kind))}
                refs.extend(f"{provider.id}/{name}" for name in names.values())
        return {
            "config": {"path": str(self.providers.store.path()), "error": config_error},
            "problems": problems,
            "providers": providers,
            "models": models,
            **{f"{kind}_models": refs for kind, refs in others.items()},
            # Only those that have a choice.
            "image_qualities": {
                ref: list(offered) for ref in others["image"]
                if (offered := image_qualities(str(registry.get(ref.partition("/")[0]).base_url), ref.partition("/")[2]))
            },
            "automatic_choices": list(automatic_choices),
            "role_choices": list(role_choices),
            "templates": [item.as_dict() for item in PROVIDER_TEMPLATES if item.id not in ids],
        }

    def _listed_context(self, registry: ProviderRegistry) -> dict[str, dict[str, int]]:
        found = {}
        for provider in registry.providers:
            listed = self.cache.load(provider.id)
            if listed is None:
                continue
            windows = dict(listed.context_windows)
            for name, item in listed.metadata.items():
                if item.context_window and item.context_window > 0 and name not in windows:
                    windows[name] = item.context_window
            if windows:
                found[provider.id] = windows
        return found

    def _listed_capabilities(self, registry: ProviderRegistry) -> dict[str, dict[str, tuple[ModelCapability, ...]]]:
        found = {}
        for provider in registry.providers:
            listed = self.cache.load(provider.id)
            if listed is not None:
                found[provider.id] = {
                    name: item.capabilities for name, item in listed.metadata.items() if item.capabilities is not None
                }
        return found

    def _listed_metadata(self, registry: ProviderRegistry) -> dict[str, dict[str, ModelMetadata]]:
        cached = {provider.id: self.cache.load(provider.id) for provider in registry.providers}
        return {provider_id: dict(listed.metadata) for provider_id, listed in cached.items() if listed is not None}

    def _listed(self, registry: ProviderRegistry) -> dict[str, tuple[str, ...]]:
        listed = {}
        for provider in registry.providers:
            found = self.cache.load(provider.id)
            names = (*_manual(provider, "chat"), *(found.models if found is not None else ()))
            if names:
                unique: dict[str, str] = {}
                for name in names:
                    unique.setdefault(name.lower(), name)
                listed[provider.id] = tuple(unique.values())
        return listed


def _manual(provider: ProviderSpec, kind: str) -> list[str]:
    """The model names the person added that are of this kind. One Wright cannot place counts as a chat model."""
    placed = {"embedding", "rerank", "image", "transcription"}
    return [
        name for name in provider.manual_models
        if (found if (found := model_kind(name)) in placed else "chat") == kind
    ]


__all__ = ["ModelDirectory", "context_overrides", "price_book"]
