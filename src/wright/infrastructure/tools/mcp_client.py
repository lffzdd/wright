"""MCP(Model Context Protocol)接入层:把外部 MCP server 暴露的工具,
翻译成本系统的 `Tool`,并入工具池——本 agent 在这里扮演 MCP host/client。

为什么能"零改动下游":executor / 权限 / 协议 / 渲染全只认识 `Tool`(见 base.py),
所以接入 = 多产出几个 `Tool` 对象。MCP 的 inputSchema 与 Tool.parameters 同为
JSON Schema,映射 1:1。

本版范围(刻意收窄):只做 client、配置走 mcp.json,只接 tools
(不接 resources/prompts,不做动态 list_changed,不做 server 方向)。
transport 支持三种:stdio(子进程)、sse、http(streamable HTTP)。

—— async↔sync 桥(本模块的核心机关)——
官方 mcp SDK 是 asyncio 原生,而本系统的 ToolExecutor 是同步 + 线程池,tool.call 必须
同步返回。McpManager 因此在一条【常驻后台线程】里跑一个事件循环,所有 MCP session 都活
在这个循环里;同步世界(工作线程里的 tool.call)用 run_coroutine_threadsafe 把协程投递
过去再阻塞等结果。这样 executor 那套线程池/超时/保序逻辑一行都不用改——它看到的就是一个
普通的、会阻塞一会儿的同步工具。

session 是有状态长连接(stdio 还带子进程),所以"启动时连一次、发现一次、整段运行期保持、
退出时统一关闭",绝不每次调用现连现关。

—— 为什么整个生命周期挤在一个 _serve 协程里 ——
MCP SDK 的 stdio_client / ClientSession 是 anyio 上下文管理器,内部用 task-bound 的
cancel scope:进入(__aenter__)和退出(__aexit__)必须在【同一个 anyio 任务】里,否则
报 "exit cancel scope in a different task"。而 run_coroutine_threadsafe 每次投递都是一个
独立任务——若在 A 任务里 open、在 B 任务里 close 必炸。所以 _serve 在一个任务里把
"打开所有 session → 交出工具 → park 等关闭信号 → 退出上下文" 一气呵成。工具调用
(call_tool)从工作线程另起任务投递是安全的(只是收发流,不碰 cancel scope)。
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Mapping, Sequence
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeoutError
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...core.lazy_import import lazy_module
from ...core.logger import get_logger
from ...domain.model.tool import ArtifactRef, ToolAccess, ToolResult
from ...domain.model.tool_definition import ALL_ROLES, Tool
from ...domain.model.tool_runtime import ToolRuntime
from ..storage.artifacts import ArtifactStore
from .mcp_oauth import OAuthBrowser, OAuthStorage, oauth_provider

if TYPE_CHECKING:
    from mcp import ClientSession

logger = get_logger(__name__)

# 没有配置 MCP server 时用不到这个 SDK,连接第一个 server 时才加载。
mcp = lazy_module("mcp")
mcp_sse = lazy_module("mcp.client.sse")
mcp_stdio = lazy_module("mcp.client.stdio")
mcp_http = lazy_module("mcp.client.streamable_http")

_SUPPORTED_IMAGE_MEDIA_TYPES = frozenset({
    "image/png", "image/jpeg", "image/webp", "image/gif",
})


@dataclass
class McpServerConfig:
    """一个 MCP server 的接入参数(对标 mcp.json 里 mcpServers 的一条)。

    transport 决定用到哪些字段:
      - "stdio":command(必填)/ args / env —— 起子进程。
      - "sse" / "http":url(必填)/ headers —— 连远端 HTTP 端点。
    """

    name: str
    transport: str = "stdio"
    # stdio 用:
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] | None = None
    # sse / http 用:
    url: str | None = None
    headers: dict[str, str] | None = None
    config_file: Path | None = None
    enabled: bool = True


def load_mcp_config(path: Path, *, include_disabled: bool = False) -> list[McpServerConfig]:
    """读一份 mcp.json,解析出所有 server 配置(stdio / sse / http 三种 transport)。

    格式:{"mcpServers": {"<name>": {...}}},条目里:
      - stdio:{"command", "args"?, "env"?, "enabled"?}(或显式 "type": "stdio")。
      - sse  :{"type": "sse",  "url", "headers"?, "enabled"?}。
      - http :{"type": "http", "url", "headers"?, "enabled"?}("streamable-http" 同义)。
    transport 优先看 type;缺省时由字段推断(有 command → stdio,有 url → http)。
    ``enabled: false`` 的条目默认跳过(不随会话启动);传入 ``include_disabled=True`` 时保留。
    缺关键字段(stdio 无 command / 远端无 url)→ 跳过并 warn。
    文件不存在 → 返回空列表(没配 MCP 是正常情况,不报错)。
    """
    if not path.exists():
        return []

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("failed to read MCP config %s: %s", path, e)
        return []

    servers = raw.get("mcpServers")
    if not isinstance(servers, dict):
        return []
    return parse_mcp_servers(servers, path, include_disabled=include_disabled)


def parse_mcp_servers(
    servers: Mapping[str, Any], path: Path | None = None, *, include_disabled: bool = False,
) -> list[McpServerConfig]:
    """解析 ``mcpServers`` 对象本身；``path`` 是它的来源文件，编辑器等直接传入的没有。"""
    configs: list[McpServerConfig] = []
    for name, entry in servers.items():
        if not isinstance(entry, dict):
            logger.warning("skipping MCP server %r: config is not an object", name)
            continue

        enabled = entry.get("enabled") is not False
        if not enabled and not include_disabled:
            continue

        # transport:显式 type 优先(streamable-http 归一为 http),否则按字段推断。
        transport = entry.get("type")
        if transport == "streamable-http":
            transport = "http"
        if transport is None:
            transport = "stdio" if entry.get("command") else "http" if entry.get("url") else None

        if transport == "stdio":
            command = entry.get("command")
            if not command:
                logger.warning("skipping MCP server %r: stdio requires a command field", name)
                continue
            configs.append(
                McpServerConfig(
                    name=name,
                    transport="stdio",
                    command=command,
                    args=list(entry.get("args") or []),
                    env=entry.get("env"),
                    enabled=enabled,
                )
            )
        elif transport in ("sse", "http"):
            url = entry.get("url")
            if not url:
                logger.warning("skipping MCP server %r: %s requires a url field", name, transport)
                continue
            configs.append(
                McpServerConfig(
                    name=name,
                    transport=transport,
                    url=url,
                    headers=entry.get("headers"),
                    config_file=path,
                    enabled=enabled,
                )
            )
        else:
            logger.warning(
                "skipping MCP server %r: unknown transport (type=%r, and no command/url)",
                name,
                entry.get("type"),
            )
    return configs


def load_mcp_configs(paths: Sequence[Path], *, include_disabled: bool = False) -> list[McpServerConfig]:
    """按顺序加载多份 mcp.json,后出现的同名 server 覆盖前面的(含停用状态)。"""
    by_name: dict[str, McpServerConfig] = {}
    for path in paths:
        for config in load_mcp_config(path, include_disabled=True):
            by_name[config.name] = config
    return [config for config in by_name.values() if include_disabled or config.enabled]


class McpManager:
    """持有一条常驻事件循环线程 + 所有 MCP session,负责连接、工具发现与关闭。

    用法:
        mgr = McpManager(load_mcp_configs([user_mcp, project_mcp]))
        mcp_tools = mgr.start()          # 连接 + 发现,返回已包装好的 Tool 列表
        ...                              # 整段 agent 运行期 session 保持存活
        mgr.shutdown()                   # 关闭所有 session / 子进程
    """

    def __init__(
        self,
        configs: list[McpServerConfig],
        call_timeout: float = 30.0,
        startup_timeout: float = 30.0,
        artifact_store: ArtifactStore | None = None,
    ):
        self.configs = configs
        # 单次工具调用超时:应与外层 executor 的 tool_timeout 对齐。
        self.call_timeout = call_timeout
        # 启动(连接 + 发现)整体超时:某个 server 卡在 initialize 时不至于永久挂起。
        self.startup_timeout = startup_timeout
        self.artifact_store = artifact_store
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self.loop.run_forever, name="mcp-loop", daemon=True
        )
        self.sessions: dict[str, ClientSession] = {}
        # 每个 server 的连接结果,按配置顺序;供界面展示,不参与调用。
        self._statuses: dict[str, dict[str, Any]] = {}
        self._started = False
        self._serve_future: Future | None = None  # _serve 任务句柄(线程安全)
        self._ready: Future | None = None  # _serve 交回工具列表的通道
        self._shutdown_event: asyncio.Event | None = None  # 在 loop 上创建

    def _run(self, coro, timeout: float | None = None):
        """把协程投递到事件循环线程并【同步阻塞】等结果——同步世界↔async 的桥。"""
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return fut.result(timeout=timeout)

    def start(self) -> list[Tool]:
        """起事件循环线程,并行连接所有 server 并发现工具。返回包装好的 Tool 列表。

        没有任何 server 配置时直接返回空列表(连线程都不必起)。
        超过 startup_timeout 还没就绪的 server 记为失败,不影响其余 server,
        也不让会话启动失败。
        """
        if not self.configs:
            return []
        self._thread.start()
        self._started = True
        self._ready = Future()
        # _serve 是一个长生命周期任务:并行连接 → 交回工具 → park → 关闭。
        self._serve_future = asyncio.run_coroutine_threadsafe(self._serve(), self.loop)
        # _serve 自己按 startup_timeout 截止;这里的超时只防事件循环本身卡死。
        try:
            return self._ready.result(timeout=self.startup_timeout + 10)
        except FutureTimeoutError:
            logger.warning("MCP startup did not finish; continuing without MCP tools")
            for cfg in self.configs:
                self._statuses.setdefault(
                    cfg.name, _failed_status(TimeoutError("MCP startup did not finish"))
                )
            return []

    async def _serve(self) -> None:
        """每个 server 一个任务,各自在同一个任务里完成 open → 服务 → close。

        anyio 要求 cancel scope 在进入它的任务里退出,所以每个 server 的
        AsyncExitStack 都只在自己的任务中进入和退出。
        """
        self._shutdown_event = asyncio.Event()
        tasks: list[asyncio.Task] = []
        try:
            ready = {cfg.name: self.loop.create_future() for cfg in self.configs}
            tasks = [
                asyncio.create_task(
                    self._serve_one(cfg, ready[cfg.name]), name=f"mcp:{cfg.name}"
                )
                for cfg in self.configs
            ]
            await asyncio.wait(list(ready.values()), timeout=self.startup_timeout)
            tools: list[Tool] = []
            for cfg, task in zip(self.configs, tasks, strict=True):
                pending = ready[cfg.name]
                if not pending.done():
                    # 卡在连接或发现阶段:记为失败并取消,其余 server 照常可用。
                    logger.warning(
                        "MCP server %r did not respond within %.0fs, skipped",
                        cfg.name,
                        self.startup_timeout,
                    )
                    self._statuses[cfg.name] = _failed_status(
                        TimeoutError(f"no response within {self.startup_timeout:g}s")
                    )
                    task.cancel()
                    continue
                tools.extend(pending.result())
            # 按配置顺序交回工具列表让 start() 返回;各 server 任务继续 park。
            assert self._ready is not None
            self._ready.set_result(tools)
            await self._shutdown_event.wait()
        except Exception as e:
            # 还没交回工具就崩了 → 把异常抛给 start();否则只能 log。
            if self._ready is not None and not self._ready.done():
                self._ready.set_exception(e)
            else:
                logger.warning("MCP serve task failed: %s", e)
        finally:
            self._shutdown_event.set()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

    async def _serve_one(self, cfg: McpServerConfig, ready: asyncio.Future) -> None:
        """连接一个 server、交回它的工具,然后保持 session 直到关闭。"""
        try:
            async with AsyncExitStack() as stack:
                try:
                    session = await self._connect_one(stack, cfg)
                    listed = await session.list_tools()
                except Exception as e:
                    # 单个 server 连不上不拖垮整体:log 后跳过,其余照常。
                    logger.warning("MCP server %r failed to connect, skipped: %s", cfg.name, e)
                    self._statuses[cfg.name] = _failed_status(e)
                    if not ready.done():
                        ready.set_result([])
                    return
                wrapped = [self._wrap(cfg.name, session, item) for item in listed.tools]
                if ready.done():
                    return
                self.sessions[cfg.name] = session
                self._statuses[cfg.name] = {
                    "status": "connected",
                    "tools": [tool.name for tool in wrapped],
                    "error": None,
                }
                logger.info("MCP server %r connected with %d tools", cfg.name, len(wrapped))
                ready.set_result(wrapped)
                assert self._shutdown_event is not None
                await self._shutdown_event.wait()
            # AsyncExitStack 在此退出——与进入它的是【同一个任务】。
        finally:
            self.sessions.pop(cfg.name, None)
            if not ready.done():
                ready.set_result([])

    async def _connect_one(
        self, stack: AsyncExitStack, cfg: McpServerConfig, auth=None,
    ) -> ClientSession:
        # 按 transport 建立 read/write 流;子进程/连接的生命周期挂在 stack 上,
        # _serve 退出时一次性按相反顺序拆掉。三种 transport 之后的 session 处理完全一致。
        if auth is None and cfg.url and cfg.config_file:
            storage = OAuthStorage(cfg.config_file, cfg.name, cfg.url)
            if storage.path.exists() and not any(name.lower() == "authorization" for name in (cfg.headers or {})):
                auth = oauth_provider(cfg.url, storage)
        if cfg.transport == "stdio":
            assert cfg.command is not None  # load_mcp_config 已保证 stdio 必有 command
            params = mcp.StdioServerParameters(
                command=cfg.command, args=cfg.args, env=cfg.env
            )
            read, write = await stack.enter_async_context(mcp_stdio.stdio_client(params))
        elif cfg.transport == "sse":
            assert cfg.url is not None  # 远端 transport 必有 url
            read, write = await stack.enter_async_context(
                mcp_sse.sse_client(url=cfg.url, headers=cfg.headers, **({"auth": auth} if auth is not None else {}))
            )
        elif cfg.transport == "http":
            assert cfg.url is not None
            # streamable http 产出 3 元组,第三个是 get_session_id,本系统用不到。
            read, write, _ = await stack.enter_async_context(
                mcp_http.streamablehttp_client(url=cfg.url, headers=cfg.headers, **({"auth": auth} if auth is not None else {}))
            )
        else:
            raise ValueError(f"unknown transport: {cfg.transport!r}")

        session = await stack.enter_async_context(mcp.ClientSession(read, write))
        await session.initialize()
        return session

    async def check_connection(self, config: McpServerConfig, *, authenticate: bool = False) -> dict[str, Any]:
        browser = None
        auth = None
        storage = None
        try:
            if authenticate:
                if not config.url or config.config_file is None:
                    raise ValueError("Browser authorization is only available for remote MCP services")
                browser = OAuthBrowser()
                storage = OAuthStorage(config.config_file, config.name, config.url, staged=True)
                auth = oauth_provider(config.url, storage, browser)
            async with AsyncExitStack() as stack:
                session = await self._connect_one(stack, config, auth=auth)
                tools = await session.list_tools()
            if storage is not None:
                storage.commit()
            return {"status": "connected", "tool_count": len(tools.tools), "log": ["connected", "tools_listed"]}
        except Exception as exc:
            status = _failed_status(exc)
            return {
                "status": status["status"],
                "tool_count": 0,
                "log": [status["status"]],
                "error": status["error"],
            }
        finally:
            if browser is not None:
                browser.close()

    def _wrap(self, server: str, session: ClientSession, mcp_tool) -> Tool:
        """把一个 MCP tool 包装成本系统的 Tool。"""
        # 命名空间防撞名:既避免与内置工具撞,也避免多 server 之间撞(对标 Claude Code)。
        full_name = f"mcp__{server}__{mcp_tool.name}"

        def call(args: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
            try:
                result = self._run(
                    session.call_tool(
                        mcp_tool.name,
                        args,
                        # MCP 协议层的读超时:让远端调用自己到点放弃(协程内部抛错),
                        # 比纯靠下面的 future 超时更干净(不留孤儿协程)。
                        read_timeout_seconds=timedelta(seconds=self.call_timeout),
                    ),
                    # future 超时只作兜底,给协议层超时留点 headroom 让它先触发。
                    timeout=self.call_timeout + 5,
                )
            except Exception as e:
                return ToolResult.fail(f"{type(e).__name__}: {e}")
            scope = runtime.capabilities.scope if runtime.capabilities is not None else None
            return _to_tool_result(
                result,
                artifact_store=self.artifact_store,
                run_id=scope.run_id if scope is not None else "",
                call_id=runtime.tool_call_id,
            )

        def describe_access(args: dict[str, Any]) -> ToolAccess:
            del args
            # MCP schemas do not reliably describe side effects.  Keep the
            # conservative external_unknown classification at this boundary.
            return ToolAccess(
                frozenset({"external_unknown"}),
                subject=f"{server}:{mcp_tool.name}",
                risk_flags=("external_mcp",),
                reason=f"external MCP tool from server {server!r}",
            )

        return Tool(
            name=full_name,
            roles=ALL_ROLES,
            description=mcp_tool.description or "",
            parameters=mcp_tool.inputSchema,  # JSON Schema 同构,直接透传
            call=call,
            access_descriptor=describe_access,
            # is_concurrency_safe 不传:沿用默认(排他执行)。远程副作用未知,延续
            # base.py 的保守默认最稳妥。
            # timeout_owner="tool":MCP 调用用 read_timeout_seconds 自带超时语义,
            # 不需要 executor 再叠一层 deadline 计时器去取消一个本就被 future 阻塞的调用。
            timeout_owner="tool",
        )

    def servers(self) -> list[dict[str, Any]]:
        """每个已配置 server 的状态:connected / failed / auth_required,及其工具名。"""
        result = []
        for cfg in self.configs:
            status = self._statuses.get(cfg.name, {"status": "failed", "tools": [], "error": "not connected"})
            result.append({"name": cfg.name, **status, "tools": list(status["tools"])})
        return result

    def shutdown(self) -> None:
        """关闭所有 session / 子进程,并停掉事件循环线程。可重复调用。"""
        if not self._started:
            if not self.loop.is_closed():
                self.loop.close()
            return
        try:
            # 给 park 中的 _serve 发关闭信号,它会在自己的任务里退出 AsyncExitStack。
            if self._shutdown_event is not None:
                self.loop.call_soon_threadsafe(self._shutdown_event.set)
            if self._serve_future is not None:
                self._serve_future.result(timeout=5)  # 等 session 干净关闭
        except Exception as e:
            logger.warning("error while closing MCP session: %s", e)
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self._thread.join(timeout=5)
            self._started = False
            if not self.loop.is_closed():
                self.loop.close()


def _failed_status(error: BaseException) -> dict[str, Any]:
    """连不上的 server;认证失败单独标出,界面据此提示重新认证。"""
    text = f"{type(error).__name__}: {error}"[:300]
    auth = any(marker in text for marker in ("401", "403", "Unauthorized", "Forbidden", "invalid_token"))
    return {"status": "auth_required" if auth else "failed", "tools": [], "error": text}


def _to_tool_result(
    result, *, artifact_store: ArtifactStore | None = None,
    run_id: str = "", call_id: str = "",
) -> ToolResult:
    """把 MCP 的 CallToolResult 翻译成本系统的 ToolResult。

    content 是类型化块的列表(TextContent / ImageContent / ...):文本块拼接,
    非文本块降级成类型占位描述。isError=True → fail。
    """
    parts: list[str] = []
    content: list[dict[str, Any]] = []
    artifacts: list[ArtifactRef] = []
    for block in result.content or []:
        text = getattr(block, "text", None)
        if text is not None:
            parts.append(text)
            content.append({"type": "text", "text": str(text)})
            continue
        block_type = str(getattr(block, "type", "unknown"))
        if block_type == "image":
            data = getattr(block, "data", "")
            mime = str(getattr(block, "mimeType", "image/*"))
            if mime not in _SUPPORTED_IMAGE_MEDIA_TYPES:
                content.append({
                    "type": "image", "media_type": mime,
                    "unsupported": "unsupported image media type",
                })
                parts.append(f"[MCP image unavailable: unsupported media type {mime}]")
            elif artifact_store is None:
                content.append({"type": "image", "media_type": mime, "unavailable": "artifact storage is unavailable"})
                parts.append("[MCP image unavailable: artifact storage is not configured]")
            else:
                try:
                    ref = artifact_store.register_base64(
                        str(data), name="mcp-image", run_id=run_id,
                        call_id=call_id, media_type=mime,
                    )
                except ValueError as exc:
                    content.append({"type": "image", "media_type": mime, "error": str(exc)})
                    parts.append(f"[MCP image unavailable: {exc}]")
                else:
                    artifacts.append(ref)
                    content.append({"type": "image", "artifact_id": ref.id, "media_type": mime})
                    parts.append(f"[MCP image artifact: {ref.id}]")
        elif block_type == "resource_link":
            uri = str(getattr(block, "uri", ""))
            content.append({"type": "resource_link", "uri": uri, "name": str(getattr(block, "name", ""))})
            parts.append(f"[MCP resource reference: {uri}]")
        else:
            content.append({"type": block_type, "value": repr(block)})
            parts.append(f"[{block_type} content preserved]")
    text = "\n".join(parts)
    structured = getattr(result, "structuredContent", None)
    data = {"content": text}
    if structured is not None:
        data["structured_content"] = structured

    if getattr(result, "isError", False):
        # An MCP error can still carry a useful typed diagnostic or a managed
        # artifact.  Keep those references available to the caller/UI while
        # preserving the failure status; do not turn a partial result into
        # success just because it has content.
        return ToolResult.fail(
            text or "MCP tool returned an error", data,
            content=content, artifacts=artifacts,
        )
    return ToolResult.success(data, summary=text[:1_000], content=content, artifacts=artifacts)
