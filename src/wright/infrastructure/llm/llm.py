"""
LLM 传输层：屏蔽"流式 / 非流式"的差异，对外统一吐出事件流。

核心思想：
    "内容是逐 token 到达，还是一次性到达"是底层传输细节，
    不应该泄漏给主循环和展示层。LLMClient 把这个差异在这里抹平：

    - 流式：边收 chunk 边 yield ReasoningDelta/ContentDelta（保证实时），
            chunk 循环结束后再 yield 一个 ContentDone（携带完整内容）。
    - 非流式：内部一次性拿到完整响应，直接 yield 一个 ContentDone。

    实时打印靠 Delta，完整内容靠 Done —— 上层永远只消费事件，
    不需要知道也不关心底层走的是哪条路径。
"""

import importlib
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any
from urllib.parse import urlparse

from ...core.lazy_import import lazy_module
from ...domain.gateway.credentials import API_KEY, NO_CREDENTIAL
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.model.llm import ModelRequest
from ...domain.model.llm.anthropic_adapter import MessagesAdapter
from ...domain.model.llm.anthropic_adapter import (
    takes_tool_changes as claude_takes_changes,
)
from ...domain.model.llm.catalog import (
    ModelCatalog,
    ModelRoute,
    ModelRouteError,
    choose_protocol,
)
from ...domain.model.llm.events import (
    ContentDelta,
    ContentDone,
    LLMEvent,
    ModelRetry,
    ModelWaiting,
    ReasoningDelta,
    UsageEvent,
)
from ...domain.model.llm.images import has_images, without_images
from ...domain.model.llm.lookup_support import tool_lookup_way
from ...domain.model.llm.model_adapters import (
    ChatAdapter,
    ResponsesAdapter,
    has_responses_state,
)
from ...domain.model.llm.model_errors import (
    ModelReplyError,
    ReplyEnded,
    resolve_transport,
    takes_no_images,
)
from ...domain.model.llm.model_names import effort_levels_by_name, nearest_effort
from ...domain.model.llm.pricing import PriceBook
from ...domain.model.llm.provider_usage import usage_from_provider
from ...domain.model.llm.tool_changes import (
    gpt_takes_changes,
    is_tool_change,
    refuses_changes,
    with_tools_upfront,
)
from ...domain.model.llm.tool_lookup import (
    looks_up,
    refuses_lookup,
    without_lookup,
)
from ...domain.model.tool import ArtifactRef
from ..storage.artifacts import ArtifactStore
from ..storage.attachments import AttachmentError, AttachmentStore
from ..storage.images import data_url
from .anthropic_client import (
    CONNECT_TIMEOUT,
    INLINE_TOOLS_BETA,
    STREAM_MAX_TOKENS,
    AnthropicMessagesClient,
)
from .attempts import FIRST_SIGN_SECONDS, with_retries
from .usage_ledger import UsageLedger

# Loaded by the first request, so opening a session does not wait for the SDK.
openai = lazy_module("openai")

# The part of each SDK that a request uses; the SDKs load these late on their own.
_SDK_PARTS = {
    "chat": "openai.resources.chat",
    "responses": "openai.resources.responses",
    "messages": "anthropic.resources.beta",
}


def load_sdk(transport: str) -> None:
    """Import now what the first request over ``transport`` would import."""
    importlib.import_module(_SDK_PARTS[transport])


class LLMClient(ILLMProvider):
    def __init__(
        self,
        base_url: str | None,
        api_key: str | None,
        model: str | None,
        context_limit: int | None = None,
        stream: bool = True,
        max_attempts: int = 5,
        base_wait: float = 1.0,
        max_wait: float = 60.0,
        response_format: dict | None = None,
        transport: str = "auto",
        attachment_store: AttachmentStore | None = None,
        artifact_store: ArtifactStore | None = None,
        route: ModelRoute | None = None,
    ):

        if base_url is None or api_key is None or model is None:
            raise ValueError(
                "base_url, api_key, and model are required. Pass them or set the environment variables."
            )

        self._client: Any = None
        self.base_url = base_url
        self._api_key = api_key
        # Where the current model was routed; None for a client built from a bare endpoint.
        self._route = route
        if route is not None:
            self.transport_name = choose_protocol(route, transport)
        else:
            self.transport_name = resolve_transport(base_url, transport)
        # Set by composition: finds the endpoint of a newly selected model.
        self.router: Callable[[str], ModelRoute] | None = None
        # An explicitly asked-for protocol (--transport); "auto" follows each provider.
        self.transport_preference = "auto"
        self.attachment_store = attachment_store
        self.artifact_store = artifact_store
        self.session_attachments: dict[str, Any] = {}
        # Endpoint and model of requests that were refused because of their images.
        self._text_only: set[tuple[str, str]] = set()
        self.model = model
        self.context_limit = context_limit
        # Set by composition from the built-in list and llm.prices.
        self.price_book: PriceBook | None = None
        self.usage_ledger: UsageLedger | None = None
        self.session_id: str | None = None
        # Which work the requests are made for, for the usage ledger.
        self.current_work: Callable[[], str] = str
        self.monthly_budget: Callable[[], int] = lambda: 0
        self.max_output_tokens = 0
        self.reasoning_effort = "default"
        self.fast_client: LLMClient | None = None
        self.plan_client: LLMClient | None = None
        # Writes conversation summaries for /compact; None uses this client.
        self.compact_client: LLMClient | None = None
        self.fallback_client: LLMClient | None = None
        self.stream = stream
        self.max_attempts = max_attempts
        self.base_wait = base_wait
        self.max_wait = max_wait
        # How long a connection may stay silent, from ``llm.idle_timeout``. Set before the first request.
        self.idle_timeout = 300.0
        self.response_format = response_format
        self.chat_adapter = ChatAdapter(self._attachment_data_url, self._artifact_data_url)
        self.responses_adapter = ResponsesAdapter(self._attachment_data_url, self._artifact_data_url)
        self.messages_adapter = MessagesAdapter(self._attachment_data_url, self._artifact_data_url)
        # Created on first use for the current endpoint (see _messages_client).
        self._anthropic: AnthropicMessagesClient | None = None
        # Endpoint and model of requests that were refused because tools joined partway.
        self._tools_first: set[tuple[str, str]] = set()
        # The same for requests that let the provider load the tools a search finds.
        self._tools_listed: set[tuple[str, str]] = set()
        # Tests inject an httpx2 client with a mock transport here.
        self.anthropic_http_client: Any = None

    @classmethod
    def for_route(cls, route: ModelRoute, *, transport: str | None = None, **options: Any) -> "LLMClient":
        """A client for one routed model; ``transport`` overrides the provider's protocol."""
        client = cls(
            base_url=route.base_url,
            api_key=route.api_key,
            model=route.ref,
            context_limit=route.context_limit,
            transport=transport or "auto",
            route=route,
            **options,
        )
        client.transport_preference = transport or "auto"
        return client

    @property
    def client(self) -> Any:
        """The OpenAI SDK client for the current endpoint and key, made when first asked for."""
        client = self._client
        if client is None:
            client = self._client = openai.OpenAI(
                base_url=self.base_url, api_key=self._api_key,
                # Requests are retried here, where the wait is visible and can be stopped.
                max_retries=0, timeout=openai.Timeout(self.idle_timeout, connect=CONNECT_TIMEOUT),
            )
        return client

    @client.setter
    def client(self, value: Any) -> None:
        self._client = value

    @property
    def route(self) -> ModelRoute | None:
        return self._route

    @property
    def output_limit(self) -> int | None:
        """The most reply tokens a streamed request asks for, when the request sets one."""
        if self.transport_name == "messages":
            return STREAM_MAX_TOKENS
        return self.max_output_tokens or None

    @property
    def api_model(self) -> str:
        """The name sent to the API: the routed name for the current model, else the model itself."""
        route = self._route
        if route is not None and route.ref == self.model:
            return route.model
        return self.model

    def retarget(self, model: str) -> Callable[[], None]:
        """Select ``model``, moving to its endpoint; returns an undo.

        Raises ``ModelRouteError`` when the model cannot be reached, leaving
        the client unchanged. A new endpoint gets a new SDK client, so a
        shallow copy of this client can be retargeted without touching it.
        """
        previous = (
            self._client, self.base_url, self._api_key, self.transport_name,
            self.model, self.context_limit, self._route,
        )

        def undo() -> None:
            (self._client, self.base_url, self._api_key, self.transport_name,
             self.model, self.context_limit, self._route) = previous

        if self.router is None:
            self.model = model
            return undo
        route = self.router(model)
        transport = choose_protocol(route, self.transport_preference)
        if (route.base_url, route.api_key) != (self.base_url, self._api_key):
            self.base_url, self._api_key = route.base_url, route.api_key
            self._client = None
        self.transport_name = transport
        self._route = route
        self.model = model
        self.context_limit = route.context_limit
        return undo

    def _refresh_credential(self) -> None:
        """Use the credential that is set now: a sign-in token expires within the hour, and a key can be replaced."""
        route = self._route
        if route is None or self.router is None or route.ref != self.model:
            return
        try:
            fresh = self.router(route.ref)
        except ModelRouteError:
            if route.refreshes:
                raise
            return  # taken out of the settings meanwhile; this session keeps what it started with
        self._route = fresh
        if (fresh.base_url, fresh.api_key) == (route.base_url, self._api_key):
            return
        if fresh.auth != route.auth and self.transport_name != "responses":
            self.transport_name = choose_protocol(fresh, self.transport_preference)
        self.base_url, self._api_key = fresh.base_url, fresh.api_key
        self._client = None

    def __call__(
        self,
        request: ModelRequest | list[dict[str, Any]],
        *,
        tools: list[dict] | None = None,
        response_format: dict | None = None,
    ) -> Iterator[LLMEvent]:
        """调用一次 LLM，以事件流的形式产出结果。

        Args:
            messages: 完整对话上下文

        Yields:
            LLMEvent: ReasoningDelta / ContentDelta /   ContentDone / UsageEvent
        """
        primary, selected = self._answering(request)
        started = False
        try:
            for event in primary._accounted_request(selected, tools=tools, response_format=response_format):
                started = started or not isinstance(event, (ModelWaiting, ModelRetry))
                yield event
        except Exception as exc:
            fallback = self.fallback_client
            status = getattr(exc, "status_code", 0)
            messages = request.messages if isinstance(request, ModelRequest) else request
            compatible = fallback is not None and (
                not has_responses_state(messages) or fallback.transport_name == "responses"
            )
            retryable = isinstance(status, int) and (status == 429 or status >= 500)
            if started or not compatible or not retryable:
                raise
            yield from fallback._accounted_request(
                fallback._for_client(request), tools=tools, response_format=response_format,
            )

    def _answering(self, request: ModelRequest | list[dict[str, Any]]):
        """The client that answers ``request``, and the request as that client sends it."""
        if isinstance(request, ModelRequest) and request.metadata.get("interaction_mode") == "plan" and self.plan_client:
            if not has_responses_state(request.messages) or self.plan_client.transport_name == "responses":
                return self.plan_client, self.plan_client._for_client(request)
        return self, request

    def describe_request(self, request: ModelRequest) -> dict[str, Any]:
        """How ``request`` would go out: everything about it except its messages and tools."""
        client, selected = self._answering(request)
        model = client._api_name(selected.model or client.model)
        transport = selected.transport or client.transport_name
        budget = client.monthly_budget() if client.usage_ledger else 0
        return client._described(
            selected.response_format, model, transport, selected.cache_breakpoints,
            str(selected.metadata.get("cache_key") or ""), client._output_limit(budget), images=client._sees_images(model),
            midway=any(map(is_tool_change, selected.messages)) and client._takes_tool_changes(model, transport),
            lookup=looks_up(selected.messages, selected.tools) and bool(client._tool_lookup(model, transport)),
        )

    def _output_limit(self, budget: int) -> int:
        # Budget mode has an explicit output limit.
        return self.max_output_tokens or (4096 if budget else 0)

    def _for_client(self, request: ModelRequest | list[dict[str, Any]]):
        if isinstance(request, ModelRequest):
            return replace(request, model=self.model, transport=self.transport_name)
        return request

    def _accounted_request(
        self, request: ModelRequest | list[dict[str, Any]], *, tools: list[dict] | None, response_format: dict | None,
    ) -> Iterator[LLMEvent]:
        ledger = self.usage_ledger
        budget = self.monthly_budget() if ledger else 0
        if not ledger:
            yield from self._request(request, tools=tools, response_format=response_format)
            return
        transport = (request.transport if isinstance(request, ModelRequest) else None) or self.transport_name
        model = self._api_name(request.model or self.model) if isinstance(request, ModelRequest) else self.api_model
        output_limit = self._output_limit(budget)
        # Budget mode has a single provider attempt and an explicit output limit.
        # The Messages adapter has separate cache-write prices and cannot yet
        # prove a request's upper bound.
        bound = self._cost_bound(model, output_limit) if transport != "messages" else None
        identity = ledger.begin(
            budget, bound if budget else None, session_id=self.session_id,
            model=model, provider=self._route.provider if self._route else None, billing=self._billing(),
            work=self.current_work(),
        )
        cost = None
        tokens = 0
        usage = None
        try:
            for event in self._request(
                request, tools=tools, response_format=response_format, budgeted=bool(budget), output_limit=output_limit,
            ):
                if isinstance(event, UsageEvent):
                    cost = event.cost_usd
                    usage = usage_from_provider(event.usage)
                    tokens = usage.prompt_tokens + usage.completion_tokens
                yield event
        finally:
            ledger.settle(
                identity, cost, tokens,
                input_tokens=usage.prompt_tokens if usage else 0,
                output_tokens=usage.completion_tokens if usage else 0,
                cache_read_tokens=usage.cache_read_tokens if usage else 0,
                cache_write_tokens=usage.cache_write_tokens if usage else 0,
                reasoning_tokens=usage.reasoning_tokens if usage else 0,
            )

    def _cost_bound(self, model: str, output_limit: int) -> float | None:
        if self._plan_billed():
            return 0.0
        provider = self._route.provider if self._route else None
        price = self.price_book.price_for(model, provider=provider) if self.price_book else None
        model_spec = ModelCatalog().model(model)
        # A configured context window can be lower than the provider enforces.
        # The hard budget only admits calls with a known upper bound.
        context_limit = model_spec.context_window if model_spec is not None else None
        if price is None or not context_limit or not output_limit:
            return None
        levels = (price, price.long_context or price)
        return max(
            (max(level.input, level.cache_read or 0) * context_limit + level.output * output_limit)
            * max(1, level.off_peak_factor) / 1_000_000
            for level in levels
        )

    def _request(
        self, request: ModelRequest | list[dict[str, Any]], *, tools: list[dict] | None, response_format: dict | None,
        budgeted: bool = False, output_limit: int = 0,
    ) -> Iterator[LLMEvent]:
        self._refresh_credential()
        cache_breakpoints: tuple[int, ...] | None = None
        cache_key = ""
        on_sent: Callable[[dict[str, Any]], None] | None = None
        if isinstance(request, ModelRequest):
            on_sent = request.metadata.get("on_sent")
            cache_key = str(request.metadata.get("cache_key") or "")
            messages = request.copied_messages()
            tools = list(request.tools) if request.tools else tools
            response_format = request.response_format or response_format
            model = self._api_name(request.model or self.model)
            transport = request.transport or self.transport_name
            cache_breakpoints = request.cache_breakpoints
        else:
            messages = request
            model = self.api_model
            transport = self.transport_name
        if transport != "responses" and has_responses_state(messages):
            raise ValueError(
                "Responses continuation state cannot be sent through Chat transport"
            )
        seen = self._sees_images(model)
        pictures = has_images(messages)
        if pictures and not seen:
            messages, pictures = without_images(messages), False
        lookup = looks_up(messages, tools or [])
        if lookup and not self._tool_lookup(model, transport):
            messages, tools = without_lookup(messages, tools or [])
            lookup = False
        midway = any(is_tool_change(message) for message in messages)

        def upfront() -> None:
            nonlocal messages, tools, cache_breakpoints, midway
            messages, tools = with_tools_upfront(messages, tools or [])
            # They were counted with the messages that are gone now.
            cache_breakpoints, midway = None, False

        if midway and not self._takes_tool_changes(model, transport):
            upfront()
        while True:
            if on_sent is not None:
                on_sent(self._described(
                    response_format, model, transport, cache_breakpoints, cache_key, output_limit,
                    images=seen, midway=midway, lookup=lookup,
                ))
            try:
                yield from self._send(
                    messages, tools, response_format, model, transport, cache_breakpoints, cache_key,
                    budgeted=budgeted, output_limit=output_limit,
                )
                return
            except Exception as exc:
                # Refused before any answer, so nothing was shown yet.
                if midway and refuses_changes(exc):
                    self._tools_first.add((self.base_url, model))
                    upfront()
                elif lookup and refuses_lookup(exc):
                    self._tools_listed.add((self.base_url, model))
                    messages, tools = without_lookup(messages, tools or [])
                    lookup = False
                elif pictures and takes_no_images(exc):
                    self._text_only.add((self.base_url, model))
                    messages, pictures, seen = without_images(messages), False, False
                else:
                    raise

    @property
    def takes_tool_changes(self) -> bool:
        """Whether tools can join a conversation partway, in the provider's own form for it."""
        return self._takes_tool_changes(self.api_model, self.transport_name)

    def _takes_tool_changes(self, model: str, transport: str) -> bool:
        if (self.base_url, model) in self._tools_first:
            return False
        if transport == "responses":
            return self._openai_host() and gpt_takes_changes(model)
        host = urlparse(self.base_url or "").hostname
        return transport == "messages" and host == "api.anthropic.com" and claude_takes_changes(model)

    @property
    def tool_lookup(self) -> str:
        """How the provider loads tools that a search found, empty when it cannot."""
        return self._tool_lookup(self.api_model, self.transport_name)

    def _tool_lookup(self, model: str, transport: str) -> str:
        return "" if (self.base_url, model) in self._tools_listed else tool_lookup_way(self.base_url, model, transport)

    def _sees_images(self, model: str) -> bool:
        """False only when the model's metadata or an earlier refusal says so."""
        if (self.base_url, model) in self._text_only:
            return False
        route = self._route
        return route is None or route.model != model or route.sees_images is not False

    def _efforts(self, model: str, transport: str) -> tuple[tuple[str, ...], str]:
        route = self._route
        if route is not None and route.model == model:
            return route.efforts, route.default_effort
        return (() if transport == "messages" else effort_levels_by_name(model)), ""

    @property
    def effort_levels(self) -> tuple[str, ...]:
        """The reasoning effort levels the current model takes."""
        return self._efforts(self.api_model, self.transport_name)[0]

    @property
    def default_effort(self) -> str:
        """The level the current model uses when none is asked for, "" when not published."""
        return self._efforts(self.api_model, self.transport_name)[1]

    def _send(
        self, messages: list[dict[str, Any]], tools: list[dict] | None, response_format: dict | None, model: str,
        transport: str, cache_breakpoints: tuple[int, ...] | None, cache_key: str, *, budgeted: bool, output_limit: int,
    ) -> Iterator[LLMEvent]:
        # Budget mode reserves the cost of a single attempt.
        attempts = 1 if budgeted else self.max_attempts
        if transport == "messages":
            yield from self._retried(attempts, lambda: self._call_messages(
                messages, tools, response_format or self.response_format, model,
                cache_breakpoints, output_limit=output_limit, effort=self._effort(model, transport),
            ))
            return
        options = self._options(tools, response_format, model, transport, cache_key, output_limit)
        first_sign = None
        if transport == "responses":
            messages = self.responses_adapter.encode_input(messages, lookup=looks_up(messages, tools or []))
            if self.stream and self._openai_host():
                first_sign = min(FIRST_SIGN_SECONDS, self.idle_timeout)
            call = self._call_responses_stream if self.stream else self._call_responses_once
        else:
            call = self._call_stream if self.stream else self._call_once
            messages = self.chat_adapter.encode_messages(messages)
            options["tools"] = self._chat_tools(options["tools"])
        for event in self._retried(attempts, lambda: call(messages, options, model), first_sign):
            yield self._priced(event, model) if isinstance(event, UsageEvent) else event

    def _effort(self, model: str, transport: str) -> str | None:
        effort = nearest_effort(self.reasoning_effort, self._efforts(model, transport)[0])
        return None if effort == "default" else effort

    def _options(
        self, tools: list[dict] | None, response_format: dict | None, model: str, transport: str, cache_key: str,
        output_limit: int,
    ) -> dict[str, Any]:
        """What the Chat and Responses calls take besides the messages, before each names it its own way."""
        options = {
            "tools": tools or openai.omit,
            "response_format": response_format or self.response_format or openai.omit,
            "_reasoning": self._effort(model, transport),
            "_output_limit": output_limit or self.max_output_tokens,
        }
        if transport == "responses" and cache_key and self._openai_host():
            options["_cache_key"] = cache_key
        return options

    def _described(
        self, response_format: dict | None, model: str, transport: str, cache_breakpoints: tuple[int, ...] | None,
        cache_key: str, output_limit: int, *, images: bool, midway: bool = False, lookup: bool = False,
    ) -> dict[str, Any]:
        if transport == "messages":
            params = self._messages_params(
                [], None, response_format or self.response_format, model, cache_breakpoints,
                output_limit=output_limit, effort=self._effort(model, transport),
            )
            if midway:
                params["betas"] = [*params.get("betas", []), INLINE_TOOLS_BETA]
        else:
            options = self._options(None, response_format, model, transport, cache_key, output_limit)
            params = (self._responses_params if transport == "responses" else self._chat_params)(options, model)
        # Headers are not part of what the model gets.
        left_out = {"messages", "system", "tools", "extra_headers"}
        return {
            "transport": transport, "images": images, "tools_midway": midway, "tools_lookup": lookup,
            "cache_breakpoints": cache_breakpoints,
            "params": {
                key: value for key, value in params.items() if key not in left_out and value is not openai.omit
            },
        }

    def _retried(
        self, attempts: int, attempt: Callable[[], Iterator[LLMEvent]], first_sign: float | None = None,
    ) -> Iterator[LLMEvent]:
        return with_retries(
            attempt, attempts=attempts, base_wait=self.base_wait, max_wait=self.max_wait, first_sign=first_sign)

    def _plan_billed(self) -> bool:
        return self._billing() == "plan"

    def _billing(self) -> str | None:
        """How the route pays: "plan" for a sign-in, "key" for an API key, "free" with no credential."""
        route = self._route
        if route is None:
            return None
        if route.auth == API_KEY:
            return "key"
        return "free" if route.auth == NO_CREDENTIAL else "plan"

    def _openai_host(self) -> bool:
        """OpenAI's own API (keys and the ChatGPT sign-in), which routes a session to its cached prefix.

        Other gateways that speak Responses may reject a field they do not know.
        """
        host = urlparse(self.base_url or "").hostname or ""
        return host == "openai.com" or host.endswith(".openai.com")

    def _api_name(self, model: str) -> str:
        if model == self.model:
            return self.api_model
        if self.router is not None:
            try:
                return self.router(model).model
            except ModelRouteError:
                return model
        return model

    def _messages_client(self) -> AnthropicMessagesClient:
        current = self._anthropic
        if current is None or (current.base_url, current.api_key) != (self.base_url, self._api_key):
            current = AnthropicMessagesClient(
                self.base_url, self._api_key,
                idle_timeout=self.idle_timeout, http_client=self.anthropic_http_client,
            )
            self._anthropic = current
        return current

    def _call_messages(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict] | None,
        response_format: dict | None,
        model: str,
        cache_breakpoints: tuple[int, ...] | None,
        *,
        output_limit: int = 0,
        effort: str | None = None,
    ) -> Iterator[LLMEvent]:
        """Anthropic Messages API: prompt caching and thinking-block replay."""
        params = self._messages_params(
            messages, tools, response_format, model, cache_breakpoints, output_limit=output_limit, effort=effort,
        )
        for event in self._messages_client().call(self.messages_adapter, params, stream=self.stream):
            yield self._priced(event, model) if isinstance(event, UsageEvent) else event

    def _messages_params(
        self, messages: list[dict[str, Any]], tools: list[dict] | None, response_format: dict | None, model: str,
        cache_breakpoints: tuple[int, ...] | None, *, output_limit: int, effort: str | None,
    ) -> dict[str, Any]:
        params = self._messages_client().request_params(
            self.messages_adapter, messages, model=model, tools=tools,
            response_format=response_format, cache_breakpoints=cache_breakpoints,
            stream=self.stream,
        )
        if output_limit or self.max_output_tokens:
            params["max_tokens"] = output_limit or self.max_output_tokens
        if effort:
            params["output_config"] = {**params.get("output_config", {}), "effort": effort}
        return params

    def _priced(self, event: UsageEvent, model: str) -> UsageEvent:
        """Attach the request's list-price cost; None when the model has no known price.

        A sign-in (a ChatGPT plan) is not billed per request, so its requests cost nothing.
        """
        if event.cost_usd is not None:
            return event
        if self._plan_billed():
            return UsageEvent(event.usage, cost_usd=0.0)
        if self.price_book is None:
            return event
        usage = usage_from_provider(event.usage)
        cost = self.price_book.cost(
            model, usage.prompt_tokens, usage.completion_tokens, usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
        )
        return UsageEvent(event.usage, cost_usd=cost)

    def _attachment_data_url(self, attachment_id: str) -> str:
        if self.attachment_store is None:
            raise AttachmentError("image attachments are unavailable in this runtime")
        record = self.session_attachments.get(attachment_id)
        if record is None:
            raise AttachmentError("unknown attachment id")
        return data_url(self.attachment_store.read_bytes(record), record.media_type)

    def _chat_tools(self, tools: Any) -> Any:
        return openai.omit if tools is openai.omit else self.chat_adapter.encode_tools(tools)

    def _artifact_data_url(self, metadata: dict) -> str:
        if self.artifact_store is None:
            raise ValueError("artifact storage is not configured")
        try:
            ref = ArtifactRef(**metadata)
        except TypeError as exc:
            raise ValueError("artifact metadata is invalid") from exc
        return self.artifact_store.image_data_url(ref)

    def _call_stream(
        self, messages: list[dict[str, Any]], options: dict, model: str
    ) -> Iterator[LLMEvent]:
        """流式路径：逐 chunk 实时 yield Delta，最后汇总成 ContentDone。

        这里只做一次请求；失败、等待和重试由 attempts.with_retries 统一处理：
        首个事件之前的失败才重试，已经显示了一部分的回复交给 Agent 循环决定。
        """

        resp = self.client.chat.completions.create(messages=messages, **self._chat_params(options, model))

        try:
            yield from self._consume_chat_stream(resp)
        finally:
            # Also runs when the consumer stops early (cancellation): release
            # the HTTP connection instead of draining the rest of the answer.
            close = getattr(resp, "close", None)
            if callable(close):
                close()

    def _consume_chat_stream(self, resp) -> Iterator[LLMEvent]:
        content: list[str] = []
        reasoning: list[str] = []
        tool_calls: dict[int, dict] = {}
        finish_reason = None
        for chunk in resp:  # 走到这里说明连接已建立;中途断流让它往上抛
            usage = getattr(chunk, "usage", None)
            if chunk.choices:
                choice = chunk.choices[0]
                finish_reason = choice.finish_reason or finish_reason
                delta = choice.delta
                for call in delta.tool_calls or []:
                    merge_tool_call_delta(tool_calls, call)
                reasoning_piece = getattr(delta, "reasoning_content", None)
                content_piece = delta.content or getattr(delta, "refusal", None) or ""
                if reasoning_piece:
                    reasoning.append(reasoning_piece)
                    yield ReasoningDelta(reasoning_piece)
                if content_piece:
                    content.append(content_piece)
                    yield ContentDelta(content_piece)
            if usage:
                yield UsageEvent(usage)
        if finish_reason is None and not (content or reasoning or tool_calls):
            raise ReplyEnded("The Chat stream ended without a reply")
        yield ContentDone(
            content="".join(content), reasoning="".join(reasoning),
            tool_calls=[tool_calls[index] for index in sorted(tool_calls)],
            finish_reason=finish_reason or "incomplete",
        )

    def _call_once(
        self,
        messages: list[dict[str, Any]],
        options: dict,
        model: str,
    ) -> Iterator[LLMEvent]:
        """非流式路径：一次性拿到完整响应，直接产出一个 ContentDone。"""
        resp = self.client.chat.completions.create(messages=messages, **self._chat_params(options, model))

        message = resp.choices[0].message
        content = message.content or message.refusal or ""
        reasoning = getattr(message, "reasoning_content", None) or ""

        if getattr(resp, "usage", None):
            yield UsageEvent(resp.usage)

        yield ContentDone(
            content=content, reasoning=reasoning,
            tool_calls=[call.model_dump(exclude_none=True) for call in message.tool_calls or []],
            finish_reason=resp.choices[0].finish_reason or "incomplete",
        )

    def _responses_tools(self, tools: Any) -> Any:
        return openai.omit if tools is openai.omit else self.responses_adapter.encode_tools(tools)

    def _request_limits(self, options: dict, name: str) -> dict:
        payload = dict(options)
        maximum = payload.pop("_output_limit", 0)
        cache_key = payload.pop("_cache_key", "")
        if cache_key:
            # ChatGPT routes a request to the machine holding its cache by the session_id header;
            # the key alone rarely lands there.
            payload["prompt_cache_key"] = cache_key
            payload["extra_headers"] = {"session_id": cache_key}
        reasoning = payload.pop("_reasoning", None)
        if reasoning:
            if name == "max_output_tokens":
                payload["reasoning"] = {"effort": reasoning}
            else:
                payload["reasoning_effort"] = reasoning
        if maximum:
            payload[name] = maximum
        return payload

    def _chat_params(self, options: dict, model: str) -> dict[str, Any]:
        """A Chat request without its messages."""
        usage = {"stream_options": {"include_usage": True}} if self.stream else {}
        return {"model": model, "stream": self.stream, **usage, **self._request_limits(options, "max_completion_tokens")}

    def _responses_params(self, options: dict, model: str) -> dict[str, Any]:
        """A Responses request without its input."""
        limited = self._request_limits(options, "max_output_tokens")
        return {"model": model, "stream": self.stream, **self._responses_options(limited)}

    def _responses_options(self, options: dict) -> dict[str, Any]:
        result: dict[str, Any] = {
            "tools": self._responses_tools(options["tools"]),
            "store": False,
            "include": ["reasoning.encrypted_content"],
        }
        response_format = options["response_format"]
        if response_format is not openai.omit:
            result["text"] = {"format": response_format}
        for name in ("max_output_tokens", "reasoning", "prompt_cache_key", "extra_headers"):
            if name in options:
                result[name] = options[name]
        return result

    def _call_responses_once(
        self, messages: list[dict[str, Any]], options: dict, model: str
    ) -> Iterator[LLMEvent]:
        response = self.client.responses.create(
            input=messages, **self._responses_params(options, model),
        )
        if getattr(response, "usage", None):
            yield UsageEvent(response.usage)
        yield self.responses_adapter.decode_response(response)

    def _call_responses_stream(
        self, messages: list[dict[str, Any]], options: dict, model: str
    ) -> Iterator[LLMEvent]:
        response = self.client.responses.create(
            input=messages, **self._responses_params(options, model),
        )
        try:
            yield from self._consume_responses_stream(response)
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()

    def _consume_responses_stream(self, response) -> Iterator[LLMEvent]:
        completed = None
        for number, event in enumerate(response):
            if number == 0:
                yield ModelWaiting()  # response.created: the model has the request, however long it thinks
            if getattr(event, "type", "") == "error":
                details = {"code": getattr(event, "code", None), "message": getattr(event, "message", "")}
                raise ModelReplyError(f"Responses request failed: {details['message']}", details)
            events, finished, error = self.responses_adapter.decode_stream_event(event)
            yield from events
            if finished is not None:
                completed = finished
            if error is not None:
                usage = getattr(getattr(event, "response", None), "usage", None)
                if usage:
                    yield UsageEvent(usage)
                if completed is not None and error.startswith("incomplete:"):
                    # Cut at a limit or by a filter: a finished reply, though not one to act on.
                    yield completed
                    return
                details = completed.provider_state.get("responses_error") if completed is not None else None
                message = details.get("message") if isinstance(details, dict) else ""
                raise ModelReplyError(f"Responses request failed: {message or error}", details)
        if completed is None:
            raise ReplyEnded("Responses stream ended without response.completed")
        if getattr(completed, "usage", None):
            yield UsageEvent(completed.usage)
        yield self.responses_adapter.decode_response(completed)


def merge_tool_call_delta(tool_calls: dict[int, dict], call: Any) -> None:
    """Fold one streamed tool-call fragment into the calls seen so far.

    OpenAI sends ``index`` on every fragment, ``id``/``name`` once, and
    ``arguments`` as consecutive pieces. OpenAI-compatible servers vary:
    some omit ``index`` (one complete call per fragment), some repeat
    ``id`` and ``name`` on every fragment, some resend cumulative text.
    """
    index = getattr(call, "index", None)
    call_id = getattr(call, "id", None) or ""
    if index is None:
        known = next(
            (key for key, value in tool_calls.items() if call_id and value["id"] == call_id),
            None,
        )
        if known is not None:
            index = known
        elif call_id or not tool_calls:
            index = len(tool_calls)
        else:
            index = max(tool_calls)
    target = tool_calls.setdefault(index, {
        "id": "", "type": "function",
        "function": {"name": "", "arguments": ""},
    })
    if call_id and not target["id"]:
        target["id"] = call_id
    if getattr(call, "type", None):
        target["type"] = call.type
    function = getattr(call, "function", None)
    if function is None:
        return
    target["function"]["name"] = _merge_piece(
        target["function"]["name"], getattr(function, "name", None) or "", repeated_is_whole=True
    )
    target["function"]["arguments"] = _merge_piece(
        target["function"]["arguments"], getattr(function, "arguments", None) or "", repeated_is_whole=False
    )


def _merge_piece(current: str, piece: str, *, repeated_is_whole: bool) -> str:
    if not piece:
        return current
    if not current:
        return piece
    if repeated_is_whole and piece == current:
        return current  # the name was sent again, not extended
    if len(piece) > len(current) and piece.startswith(current):
        return piece  # cumulative resend
    return current + piece
