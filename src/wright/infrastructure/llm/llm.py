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

import base64
import importlib
import random
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any
from urllib.parse import urlparse

from ...core.lazy_import import lazy_module
from ...domain.gateway.credentials import API_KEY, NO_CREDENTIAL
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.model.llm import ModelRequest
from ...domain.model.llm.anthropic_adapter import MessagesAdapter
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
    ReasoningDelta,
    UsageEvent,
)
from ...domain.model.llm.model_adapters import (
    ChatAdapter,
    ResponsesAdapter,
    has_responses_state,
)
from ...domain.model.llm.model_errors import resolve_transport
from ...domain.model.llm.model_names import takes_reasoning_effort
from ...domain.model.llm.pricing import PriceBook
from ...domain.model.llm.provider_usage import usage_from_provider
from ...domain.model.tool import ArtifactRef
from ..storage.artifacts import ArtifactStore
from ..storage.attachments import AttachmentError, AttachmentStore
from .anthropic_client import STREAM_MAX_TOKENS, AnthropicMessagesClient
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
        max_attempts: int = 3,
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
        self.model = model
        self.context_limit = context_limit
        # Set by composition from the built-in list and llm.prices.
        self.price_book: PriceBook | None = None
        self.usage_ledger: UsageLedger | None = None
        self.session_id: str | None = None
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
        self.response_format = response_format
        self.chat_adapter = ChatAdapter(self._attachment_data_url, self._artifact_data_url)
        self.responses_adapter = ResponsesAdapter(self._attachment_data_url, self._artifact_data_url)
        self.messages_adapter = MessagesAdapter(self._attachment_data_url, self._artifact_data_url)
        # Created on first use for the current endpoint (see _messages_client).
        self._anthropic: AnthropicMessagesClient | None = None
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
            client = self._client = openai.OpenAI(base_url=self.base_url, api_key=self._api_key)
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
        """A sign-in token expires within the hour; ask the router for a live one."""
        route = self._route
        if route is None or not route.refreshes or self.router is None or route.ref != self.model:
            return
        fresh = self.router(route.ref)
        self._route = fresh
        if fresh.api_key != self._api_key:
            self._api_key = fresh.api_key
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
        primary = self
        if isinstance(request, ModelRequest) and request.metadata.get("interaction_mode") == "plan" and self.plan_client:
            if not has_responses_state(request.messages) or self.plan_client.transport_name == "responses":
                primary = self.plan_client
        selected = request if primary is self else primary._for_client(request)
        started = False
        try:
            for event in primary._accounted_request(selected, tools=tools, response_format=response_format):
                started = True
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
        output_limit = self.max_output_tokens or (4096 if budget else 0)
        # Budget mode has a single provider attempt and an explicit output limit.
        # The Messages adapter has separate cache-write prices and cannot yet
        # prove a request's upper bound.
        bound = self._cost_bound(model, output_limit) if transport != "messages" else None
        identity = ledger.begin(
            budget, bound if budget else None, session_id=self.session_id,
            model=model, provider=self._route.provider if self._route else None, billing=self._billing(),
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
        price = self.price_book.price_for(model) if self.price_book else None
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
        cache_prefix_messages: int | None = None
        cache_key = ""
        if isinstance(request, ModelRequest):
            cache_key = str(request.metadata.get("cache_key") or "")
            messages = request.copied_messages()
            tools = list(request.tools) if request.tools else tools
            response_format = request.response_format or response_format
            model = self._api_name(request.model or self.model)
            transport = request.transport or self.transport_name
            cache_prefix_messages = request.cache_prefix_messages
        else:
            messages = request
            model = self.api_model
            transport = self.transport_name
        if transport != "responses" and has_responses_state(messages):
            raise ValueError(
                "Responses continuation state cannot be sent through Chat transport"
            )
        effort = self.reasoning_effort
        reasoning = None
        if effort != "default" and takes_reasoning_effort(model) and transport != "messages":
            reasoning = "high" if effort == "max" else effort
        if transport == "messages":
            yield from self._call_messages(
                messages, tools, response_format or self.response_format, model,
                cache_prefix_messages, output_limit=output_limit,
            )
            return
        options = {
            "tools": tools or openai.omit,
            "response_format": response_format or self.response_format or openai.omit,
            "_budgeted": budgeted,
            "_reasoning": reasoning,
            "_output_limit": output_limit or self.max_output_tokens,
        }
        if transport == "responses" and cache_key and self._openai_host():
            options["_cache_key"] = cache_key
        if transport == "responses":
            events = (
                self._call_responses_stream(messages, options, model)
                if self.stream
                else self._call_responses_once(messages, options, model)
            )
        else:
            chat = (self._call_stream if self.stream else self._call_once)
            events = chat(
                self.chat_adapter.encode_messages(messages),
                {**options, "tools": self._chat_tools(options["tools"])},
                model,
            )
        for event in events:
            yield self._priced(event, model) if isinstance(event, UsageEvent) else event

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
                max_attempts=self.max_attempts, http_client=self.anthropic_http_client,
            )
            self._anthropic = current
        return current

    def _call_messages(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict] | None,
        response_format: dict | None,
        model: str,
        cache_prefix_messages: int | None,
        *,
        output_limit: int = 0,
    ) -> Iterator[LLMEvent]:
        """Anthropic Messages API: prompt caching and thinking-block replay."""
        client = self._messages_client()
        params = client.request_params(
            self.messages_adapter, messages, model=model, tools=tools,
            response_format=response_format, cache_prefix_messages=cache_prefix_messages,
            stream=self.stream,
        )
        if output_limit or self.max_output_tokens:
            params["max_tokens"] = output_limit or self.max_output_tokens
        for event in client.call(self.messages_adapter, params, stream=self.stream):
            yield self._priced(event, model) if isinstance(event, UsageEvent) else event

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
        data = base64.b64encode(self.attachment_store.read_bytes(record)).decode("ascii")
        return f"data:{record.media_type};base64,{data}"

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

        重试只包住 create()（请求建立）：流式下 429/5xx/连接错误都在这一步
        暴露，且此时尚未 yield 任何事件，重试对外完全不可见（首事件定界）。
        中途断流不重试——partial Delta 已经交给渲染层，重试会把半截回答
        打两遍且两遍内容不同；让本轮诚实失败，好过静默重复渲染。
        """

        client, attempts, output = self._request_limits(options, "max_completion_tokens")
        resp = call_with_retry(
            lambda: client.chat.completions.create(
                messages=messages,
                model=model,
                stream=True,
                stream_options={"include_usage": True},
                **output,
            ),
            max_attempts=attempts,
            base_wait=self.base_wait,
            max_wait=self.max_wait,
        )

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
        client, attempts, output = self._request_limits(options, "max_completion_tokens")
        resp = call_with_retry(
            lambda: client.chat.completions.create(
                messages=messages,
                model=model,
                stream=False,
                **output,
            ),
            max_attempts=attempts,
            base_wait=self.base_wait,
            max_wait=self.max_wait,
        )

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

    def _responses_input(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return self.responses_adapter.encode_input(messages)

    def _request_limits(self, options: dict, name: str):
        payload = dict(options)
        budgeted = payload.pop("_budgeted", False)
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
        client = self.client.with_options(max_retries=0) if budgeted else self.client
        return client, 1 if budgeted else self.max_attempts, payload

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
        client, attempts, limited = self._request_limits(options, "max_output_tokens")
        response = call_with_retry(
            lambda: client.responses.create(
                model=model, input=self._responses_input(messages), stream=False,
                **self._responses_options(limited),
            ),
            max_attempts=attempts, base_wait=self.base_wait, max_wait=self.max_wait,
        )
        if getattr(response, "usage", None):
            yield UsageEvent(response.usage)
        yield self.responses_adapter.decode_response(response)

    def _call_responses_stream(
        self, messages: list[dict[str, Any]], options: dict, model: str
    ) -> Iterator[LLMEvent]:
        client, attempts, limited = self._request_limits(options, "max_output_tokens")
        response = call_with_retry(
            lambda: client.responses.create(
                model=model, input=self._responses_input(messages), stream=True,
                **self._responses_options(limited),
            ),
            max_attempts=attempts, base_wait=self.base_wait, max_wait=self.max_wait,
        )
        try:
            yield from self._consume_responses_stream(response)
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()

    def _consume_responses_stream(self, response) -> Iterator[LLMEvent]:
        completed = None
        for event in response:
            events, finished, error = self.responses_adapter.decode_stream_event(event)
            yield from events
            if finished is not None:
                completed = finished
            if error is not None:
                if completed is not None and getattr(completed, "usage", None):
                    yield UsageEvent(completed.usage)
                raise RuntimeError(f"Responses request failed: {error}")
        if completed is None:
            raise RuntimeError("Responses stream ended without response.completed")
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


def is_retryable(exception: Exception) -> bool:
    """判断这个异常是否值得重试。

    两个子类已被隐式覆盖,不是遗漏:APITimeoutError 是 APIConnectionError
    的子类,RateLimitError 是 APIStatusError(429) 的子类。
    """
    if isinstance(exception, openai.APIConnectionError):
        return True  # 纯网络抖动
    if isinstance(exception, openai.APIStatusError):
        # 429 限流、5xx 服务端错误 → 可重试
        # 4xx 客户端错误（除429）→ 不可重试
        return exception.status_code == 429 or exception.status_code >= 500
    return False


def call_with_retry(fn: Callable, max_attempts=3, base_wait=1.0, max_wait=60.0):
    """用指数退避重试 fn()，返回它的返回值。"""
    for attempt in range(max_attempts):
        try:
            return fn()
        except Exception as exc:
            if not is_retryable(exc):
                raise  # 不可重试：立即往上抛
            if attempt == max_attempts - 1:
                raise  # 已用完所有次数：放弃
            wait = min(base_wait * (2**attempt), max_wait)
            wait += random.uniform(0, 1)  # jitter
            time.sleep(wait)
