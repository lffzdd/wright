"""MCP(Model Context Protocol)接入层:把外部 MCP server 暴露的工具,
翻译成本系统的 `Tool`,并入工具池——本 agent 在这里扮演 MCP host/client。

为什么能"零改动下游":executor / 权限 / 协议 / 渲染全只认识 `Tool`(见 base.py),
所以接入 = 多产出几个 `Tool` 对象。MCP 的 inputSchema 与 Tool.parameters 同为
JSON Schema,映射 1:1。

范围:只做 client、配置走 mcp.json,接 tools、resources 和 prompts,不做 server 方向。
transport 支持三种:stdio(子进程)、sse、http(streamable HTTP)。

分工:
  - 本文件:读配置,以及 McpManager——持有事件循环线程,把工具包装成同步的 `Tool`。
  - mcp_connection.py:一个 server 的连接、断线重连、调用、取消和失败说明。
  - mcp_stdio.py:本地 server 的进程和 stdio 收发。
  - mcp_offers.py:resources 和 prompts 的转换。
  - mcp_result.py:调用结果的转换。

—— async↔sync 桥 ——
官方 mcp SDK 是 asyncio 原生,而本系统的 ToolExecutor 是同步 + 线程池,tool.call 必须
同步返回。McpManager 因此在一条常驻后台线程里跑一个事件循环,所有 MCP session 都活在
这个循环里;工作线程里的 tool.call 用 run_coroutine_threadsafe 把协程投递过去再等结果,
等待期间留意用户的取消。

工具列表会变:server 连上得晚、断线重连、或发来 list_changed。`changed_tools` 让 Agent 在
两次模型请求之间取到新列表;列表没变时返回 None,提示缓存不受影响。
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import TimeoutError as FutureTimeoutError
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from ...core.lazy_import import lazy_module
from ...core.logger import get_logger
from ...core.paths import mcp_config_project
from ...core.variables import expand, unset_variable
from ...domain.model.mcp import (
    MCP_TOOL_PREFIX,
    mcp_entry_problem,
    mcp_prompt_command,
    mcp_secrets,
    mcp_transport,
)
from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import ALL_ROLES, Tool
from ...domain.model.tool_runtime import ToolCancelledError, ToolRuntime
from ..storage.artifacts import ArtifactStore
from ..storage.saved_results import SavedResults
from .mcp_connection import (
    McpCallCancelled,
    McpConnection,
    McpServerError,
    list_offers,
    quiet_sdk_logs,
    watched,
)
from .mcp_oauth import OAuthBrowser, OAuthStorage, oauth_provider
from .mcp_offers import (
    LIST_RESOURCES,
    MOST_RESOURCES,
    listing_result,
    prompt_text,
    reading_result,
    resource_tools,
)
from .mcp_result import to_tool_result
from .mcp_stdio import ServerOutput, stdio_transport

if TYPE_CHECKING:
    from mcp import ClientSession

logger = get_logger(__name__)

# 没有配置 MCP server 时用不到这些 SDK,连接第一个 server 时才加载。
httpx = lazy_module("httpx")
mcp = lazy_module("mcp")
mcp_types = lazy_module("mcp.types")
mcp_sse = lazy_module("mcp.client.sse")
mcp_http = lazy_module("mcp.client.streamable_http")
jsonschema = lazy_module("jsonschema")
referencing = lazy_module("referencing")

# 会话启动最多等这么久;更慢的 server 在后台继续连,连上后工具在下一次模型请求时出现。
START_WAIT = 5.0


def _http_client(headers: dict[str, str] | None = None, timeout: Any = None, auth: Any = None) -> Any:
    """SDK 默认客户端的同等设置,但空闲连接不留着复用。

    服务器重启或刚好关掉空闲连接时,复用它会让请求失败,而且分不清工具有没有执行过,
    不能自动重发(Windows 上甚至看不出连接已关)。每次新建连接只多一次握手。
    """
    return httpx.AsyncClient(
        headers=headers, auth=auth, timeout=timeout or httpx.Timeout(30.0, read=300.0), follow_redirects=True,
        limits=httpx.Limits(max_keepalive_connections=0),
    )


_THIS_MACHINE = frozenset({None, "", "localhost", "127.0.0.1", "::1", "0.0.0.0", "host.docker.internal"})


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
    args: list[str] = field(default_factory=list, repr=False)
    env: dict[str, str] | None = field(default=None, repr=False)
    # 在哪个目录里运行:项目 .wright/mcp.json 的条目是项目根目录,其他的 None 沿用 Wright 的当前目录。
    cwd: Path | None = None
    # sse / http 用:
    url: str | None = field(default=None, repr=False)
    headers: dict[str, str] | None = field(default=None, repr=False)
    config_file: Path | None = None
    enabled: bool = True
    # 秒;None 用 McpManager 的默认值。
    timeout: float | None = None
    startup_timeout: float | None = None
    # 这一条配置不能用的原因,含文件和字段;有它就不会启动,只在界面里列出来。
    problem: str = ""
    # 仓库带来、用户还没同意的 server:"unasked" 没问过,"rejected" 拒绝过。同意之前不启动。
    approval: str = ""
    # 它执行的命令或连接的地址,照文件里写的,不含凭据;给要不要同意的人看。
    summary: str = ""

    def secrets(self) -> tuple[str, ...]:
        return mcp_secrets({"env": self.env, "headers": self.headers, "args": self.args, "url": self.url})


def load_mcp_config(
    path: Path, *, include_disabled: bool = False, include_invalid: bool = False,
) -> list[McpServerConfig]:
    """读一份 mcp.json,解析出所有 server 配置(stdio / sse / http 三种 transport)。

    格式:{"mcpServers": {"<name>": {...}}},条目里:
      - stdio:{"command", "args"?, "env"?}(或显式 "type": "stdio")。
      - sse  :{"type": "sse",  "url", "headers"?}。
      - http :{"type": "http", "url", "headers"?}("streamable-http" 同义)。
      - 文字里的 ${NAME} 和 ${NAME:-默认值} 用环境变量填入。
      - 都可以有 "enabled"、"timeout"(一次调用的秒数)、"startup_timeout"(连接的秒数)。
    transport 优先看 type;缺省时由字段推断(有 command → stdio,有 url → http)。
    ``enabled: false`` 的条目默认跳过(不随会话启动);传入 ``include_disabled=True`` 时保留。
    写错的条目跳过并 warn;``include_invalid=True`` 时保留,``problem`` 说明文件、位置和原因。
    整个文件读不了时,用文件名作为一条有 ``problem`` 的记录。
    文件不存在 → 返回空列表(没配 MCP 是正常情况,不报错)。
    """
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        problem = "" if isinstance(raw, dict) else "must contain a JSON object"
        servers = raw.get("mcpServers", {}) if isinstance(raw, dict) else {}
        if not isinstance(servers, dict):
            problem = "mcpServers must be an object"
    except (ValueError, OSError) as exc:
        problem = f"cannot be read: {exc}"
    if problem:
        logger.warning("MCP config %s: %s", path, problem)
        return [McpServerConfig(path.name, config_file=path, problem=f"{path}: {problem}")] if include_invalid else []
    return parse_mcp_servers(
        {name: filled_in_entry(entry) for name, entry in servers.items()}, path,
        include_disabled=include_disabled, include_invalid=include_invalid,
    )


def filled_in_entry(entry: Any) -> Any:
    """填入 ``${NAME}``,值取自环境变量(含 ``~/.wright/.env``)。没设的名字留给 ``filled_entry_problem`` 说明。"""
    return expand(entry, os.environ)


def filled_entry_problem(entry: Any) -> str | None:
    problem = mcp_entry_problem(entry)
    if problem is not None or entry.get("enabled") is False:
        return problem
    # args 里的可能是给 shell 的变量,不算错。
    texts = {name: entry[name] for name in ("command", "url") if entry.get(name)}
    for group in ("env", "headers"):
        texts.update({f"{group}.{name}": value for name, value in (entry.get(group) or {}).items()})
    for where, text in texts.items():
        if name := unset_variable(text, os.environ):
            return f"{where}: {name} is not set; put it in ~/.wright/.env or the environment"
    return None


def parse_mcp_servers(
    servers: Mapping[str, Any], path: Path | None = None, *,
    include_disabled: bool = False, include_invalid: bool = False,
) -> list[McpServerConfig]:
    """解析 ``mcpServers`` 对象本身；``path`` 是它的来源文件，编辑器等直接传入的没有。"""
    configs: list[McpServerConfig] = []
    project = mcp_config_project(path) if path is not None else None
    for name, entry in servers.items():
        enabled = not (isinstance(entry, dict) and entry.get("enabled") is False)
        if not enabled and not include_disabled:
            continue
        problem = filled_entry_problem(entry) if path is not None else mcp_entry_problem(entry)
        if problem is not None:
            where = f"{path}: mcpServers.{name}" if path is not None else f"MCP server {name}"
            logger.warning("skipping MCP server %r: %s: %s", name, where, problem)
            if include_invalid:
                configs.append(McpServerConfig(name, config_file=path, enabled=enabled, problem=f"{where}: {problem}"))
            continue
        transport = mcp_transport(entry)
        local = transport == "stdio"
        configs.append(McpServerConfig(
            name=name,
            transport=transport,
            command=entry["command"] if local else None,
            args=list(entry.get("args") or []) if local else [],
            env=dict(entry["env"]) if local and entry.get("env") is not None else None,
            cwd=project if local else None,
            url=None if local else entry["url"],
            headers=dict(entry["headers"]) if not local and entry.get("headers") is not None else None,
            config_file=None if local else path,
            enabled=enabled,
            timeout=entry.get("timeout"),
            startup_timeout=entry.get("startup_timeout"),
        ))
    return configs


def load_mcp_configs(paths: Sequence[Path], *, include_disabled: bool = False) -> list[McpServerConfig]:
    """按顺序加载多份 mcp.json,后出现的同名 server 覆盖前面的(含停用状态)。

    写错的条目带着 ``problem`` 留在结果里:不会启动,但界面要列出来并说明怎么改。
    """
    by_name: dict[str, McpServerConfig] = {}
    for path in paths:
        for config in load_mcp_config(path, include_disabled=True, include_invalid=True):
            # 两份文件都坏时文件名相同,两条都要留着。
            key = str(path) if config.problem and config.name == path.name else config.name
            by_name[key] = config
    return [config for config in by_name.values() if include_disabled or config.enabled]


class McpManager:
    """持有一条常驻事件循环线程 + 每个 server 一个 McpConnection。

    用法:
        mgr = McpManager(load_mcp_configs([user_mcp, project_mcp]))
        mcp_tools = mgr.start()          # 连接 + 发现,返回已包装好的 Tool 列表
        ...                              # 整段 agent 运行期 session 保持存活
        mgr.shutdown()                   # 关闭所有 session / 子进程
    """

    def __init__(
        self,
        configs: list[McpServerConfig],
        call_timeout: float = 60.0,
        startup_timeout: float = 30.0,
        artifact_store: ArtifactStore | None = None,
    ):
        self.configs = configs
        # 单次工具调用超时;mcp.json 里的 timeout 优先。
        self.call_timeout = call_timeout
        # 一次连接(含工具发现)的超时;mcp.json 里的 startup_timeout 优先。
        self.startup_timeout = startup_timeout
        self.artifact_store = artifact_store
        # 状态或工具变化时调用,在事件循环线程里;不要在里面阻塞。
        self.on_change: Callable[[], None] | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._connections: dict[str, McpConnection] = {}
        self._runs: list[Any] = []
        self._changed = threading.Condition()
        self._state = "new"
        self._wrapped: dict[str, tuple[Any, Tool]] = {}
        self._seen: tuple[str, ...] | None = None
        # 每个 server 给出过的资源地址。
        self._offered: dict[str, set[str]] = defaultdict(set)

    def start(self, wait: float | None = None) -> list[Tool]:
        """起事件循环线程,并行连接所有 server 并发现工具。返回包装好的 Tool 列表。

        ``wait`` 是最多等多久;None 表示等到每个 server 连上、失败或到自己的超时。
        没等到的 server 继续在后台连。任何 server 的失败都只影响它自己。
        """
        with self._changed:
            if self._state != "new":
                return self.tools()
            self._state = "running"
            usable = [cfg for cfg in self.configs if not cfg.problem and not cfg.approval]
            if not usable:
                return []
            self._open(usable)
            longest = max(connection.startup_timeout for connection in self._connections.values()) + 5
            self._changed.wait_for(
                lambda: self._state != "running" or all(item.settled.is_set() for item in self._connections.values()),
                timeout=longest if wait is None else min(wait, longest),
            )
        return self.changed_tools(first=True) or []

    def _open(self, configs: Sequence[McpServerConfig]) -> None:
        if self.loop is None:
            quiet_sdk_logs()
            self.loop = asyncio.new_event_loop()
            self._thread = threading.Thread(target=self.loop.run_forever, name="mcp-loop", daemon=True)
            self._thread.start()
        opened = {
            cfg.name: McpConnection(cfg, self._connect_one, startup_timeout=self.startup_timeout, on_change=self._notify)
            for cfg in configs
        }
        # 整个换掉:别的线程可能正在遍历旧的。
        self._connections = {**self._connections, **opened}
        self._runs.extend(asyncio.run_coroutine_threadsafe(connection.run(), self.loop) for connection in opened.values())

    def decide(self, name: str, approved: bool) -> None:
        """用户对一个等待同意的 server 的答复;同意后立即开始连接。不在等待的名称抛 KeyError。"""
        with self._changed:
            index, cfg = next(
                ((index, cfg) for index, cfg in enumerate(self.configs) if cfg.name == name and cfg.approval), (0, None),
            )
            if cfg is None:
                raise KeyError(name)
            cfg = replace(cfg, approval="" if approved else "rejected")
            self.configs = [*self.configs[:index], cfg, *self.configs[index + 1:]]
            if approved and self._state == "running":
                self._open([cfg])
        self._notify()

    def _notify(self) -> None:
        with self._changed:
            self._changed.notify_all()
        if self.on_change is not None and self._state == "running":
            try:
                self.on_change()
            except Exception:
                logger.exception("MCP status listener failed")

    async def _connect_one(
        self, stack: AsyncExitStack, cfg: McpServerConfig, auth=None, *, output: ServerOutput | None = None,
        on_end: Callable[[], None] = lambda: None, on_error: Callable[[Exception], None] = lambda _error: None,
        on_message: Callable[[Any], Any] | None = None,
    ) -> ClientSession:
        """按 transport 建立 read/write 流并完成握手;资源都挂在 stack 上,由打开它的任务关闭。"""
        if auth is None and cfg.url and cfg.config_file:
            storage = OAuthStorage(cfg.config_file, cfg.name, cfg.url)
            if storage.path.exists() and not any(name.lower() == "authorization" for name in (cfg.headers or {})):
                auth = oauth_provider(cfg.url, storage)
        if cfg.transport == "stdio":
            assert cfg.command is not None  # 解析配置时已保证
            read, write = await stack.enter_async_context(
                stdio_transport(cfg.command, cfg.args, cfg.env, output or ServerOutput(), cfg.cwd)
            )
        else:
            assert cfg.url is not None  # 解析配置时已保证
            options: dict[str, Any] = {"auth": auth} if auth is not None else {}
            # 一次长调用期间服务器可以一直不说话,读超时不能比调用超时短。
            options["httpx_client_factory"] = _http_client
            options["sse_read_timeout"] = max(300.0, (cfg.timeout or self.call_timeout) + 60)
            if cfg.transport == "sse":
                read, write = await stack.enter_async_context(
                    mcp_sse.sse_client(url=cfg.url, headers=cfg.headers, **options)
                )
            else:
                # 第三个是 get_session_id,本系统用不到。
                read, write, _ = await stack.enter_async_context(
                    mcp_http.streamablehttp_client(url=cfg.url, headers=cfg.headers, **options)
                )
        # HTTP 的每个请求各有一个回答,读不懂的回答意味着那个请求不会再有结果;
        # stdio 和 sse 上不是消息的内容只是杂讯。
        broken = on_error if cfg.transport == "http" else lambda _error: None
        read = await stack.enter_async_context(watched(read, on_end, broken))
        session = await stack.enter_async_context(mcp.ClientSession(read, write, message_handler=on_message))
        await session.initialize()
        return session

    async def check_connection(self, config: McpServerConfig, *, authenticate: bool = False) -> dict[str, Any]:
        """连一次就断开,供设置页检查;不影响会话里的连接。"""
        quiet_sdk_logs()
        browser = None
        auth = None
        storage = None
        output = ServerOutput()
        fatal: list[Exception] = []
        try:
            if config.problem:
                raise McpServerError("config", config.problem)
            if authenticate:
                if not config.url or config.config_file is None:
                    raise ValueError("Browser authorization is only available for remote MCP services")
                browser = OAuthBrowser()
                storage = OAuthStorage(config.config_file, config.name, config.url, staged=True)
                auth = oauth_provider(config.url, storage, browser)

            async def probe() -> list[Any]:
                async with AsyncExitStack() as stack:
                    session = await self._connect_one(stack, config, auth, output=output, on_error=broken)
                    return list((await list_offers(session)).tools)

            task = asyncio.create_task(probe())

            def broken(error: Exception) -> None:
                fatal.append(error)
                task.cancel()

            tools = await task
            if storage is not None:
                storage.commit()
            return {"status": "connected", "tool_count": len(tools), "log": ["connected", "tools_listed"]}
        except asyncio.CancelledError:
            if not fatal:
                raise
            return self._check_failed(fatal[0], config, output)
        except Exception as exc:
            return self._check_failed(exc, config, output)
        finally:
            if browser is not None:
                browser.close()

    @staticmethod
    def _check_failed(error: BaseException, config: McpServerConfig, output: ServerOutput) -> dict[str, Any]:
        connection = McpConnection(config, None, startup_timeout=0, on_change=lambda: None)  # type: ignore[arg-type]
        reason, text = connection._describe(error, output, lost=False)
        status = "auth_required" if reason == "auth_required" else "failed"
        return {"status": status, "tool_count": 0, "log": [status], "error": text, "reason": reason}

    # ---- 工具 -------------------------------------------------------------

    def tools(self) -> list[Tool]:
        """每个 server 最近一次给出的工具,按配置顺序。断线的 server 的工具仍在,调用时会重连。"""
        result: list[Tool] = []
        taken: set[str] = set()
        for server, connection in self._connections.items():
            for item, own in self._items(connection):
                # 命名空间防撞名:既避免与内置工具撞,也避免多 server 之间撞(对标 Claude Code)。
                # 名称里有 __ 的两个 server 仍可能撞上,后一个让开。
                name = f"{MCP_TOOL_PREFIX}{server}__{item.name}"
                if name in taken:
                    continue
                taken.add(name)
                known = self._wrapped.get(name)
                if known is None or known[0] != item:
                    known = self._wrapped[name] = (item, self._wrap(connection, name, item, own=own))
                result.append(known[1])
        return result

    @staticmethod
    def _items(connection: McpConnection) -> list[tuple[Any, bool]]:
        """server 自己的工具,以及有 resources 时由 Wright 补上的读取工具(own 为 False)。"""
        listing = connection.snapshot.listing
        extra = resource_tools([item.name for item in listing]) if connection.snapshot.has_resources else []
        return [*((item, True) for item in listing), *((item, False) for item in extra)]

    def changed_tools(self, *, first: bool = False) -> list[Tool] | None:
        """工具列表与上次取到的不同时返回新列表,否则 None。由 Agent 在两次模型请求之间调用。"""
        if not self._connections:
            return None
        with self._changed:
            # list_changed 先于调用结果到达,新列表随后就来;等一下就不必晚一个请求。
            self._changed.wait_for(
                lambda: not any(item.refreshing for item in self._connections.values()), timeout=2,
            )
        tools = self.tools()
        seen = tuple(
            json.dumps([tool.name, tool.description, tool.parameters], sort_keys=True, default=str) for tool in tools
        )
        if not first and seen == self._seen:
            return None
        self._seen = seen
        return tools

    def _wrap(self, connection: McpConnection, full_name: str, item: Any, *, own: bool = True) -> Tool:
        """把一个 MCP tool 包装成本系统的 Tool。"""
        cfg = connection.cfg

        def call(args: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
            try:
                if not own:
                    result = self._use_resources(connection, item.name, args, runtime)
                else:
                    result = mcp_types.CallToolResult.model_validate(self._call(connection, mcp_types.CallToolRequest(
                        params=mcp_types.CallToolRequestParams(name=item.name, arguments=args),
                    ), runtime))
                    self._offered[cfg.name].update(
                        str(block.uri) for block in result.content if isinstance(block, mcp_types.ResourceLink)
                    )
            except McpCallCancelled:
                raise ToolCancelledError(f"{full_name} cancelled") from None
            except McpServerError as exc:
                return ToolResult.fail(f"MCP server {cfg.name!r}: {exc}", data={"reason_code": f"mcp.{exc.reason}"})
            except ValueError as exc:
                logger.info("MCP server %r returned an unusable result: %s", cfg.name, type(exc).__name__)
                return ToolResult.fail(
                    f"MCP server {cfg.name!r}: the tool ran, but its result does not follow the protocol",
                    data={"reason_code": "mcp.protocol"},
                )
            scope = runtime.capabilities.scope if runtime.capabilities is not None else None
            # 会话自己的临时文件夹:本会话读它不用询问,别的会话读不到,删除会话时一起删除。
            folders = runtime.access_scope.temporary if runtime.access_scope is not None else ()
            return to_tool_result(
                result,
                artifact_store=self.artifact_store,
                run_id=scope.run_id if scope is not None else "",
                call_id=runtime.tool_call_id,
                secrets=cfg.secrets(),
                saved=SavedResults(Path(folders[0]), f"{cfg.name}-{item.name}") if folders else None,
            )

        def describe_access(args: dict[str, Any]) -> ToolAccess:
            # 列出资源,或读 server 自己给出过的地址:只读,也没有把别的内容带给 server。
            # 按模板填的地址可以带上任何内容,和工具调用一样先问。
            if not own and (item.name == LIST_RESOURCES or args.get("uri") in self._offered[cfg.name]):
                return ToolAccess(
                    frozenset({"internal_read"}), subject=str(args.get("uri") or cfg.name),
                    reason=f"resources that server {cfg.name!r} offers",
                )
            # MCP schemas do not reliably describe side effects.  Keep the
            # conservative external_unknown classification at this boundary.
            return ToolAccess(
                frozenset({"external_unknown"}),
                subject=f"{cfg.name}:{item.name}",
                risk_flags=("external_mcp",),
                reason=f"external MCP tool from server {cfg.name!r}",
            )

        return Tool(
            name=full_name,
            server=cfg.name,
            roles=ALL_ROLES,
            description=item.description or "",
            parameters=usable_schema(item.inputSchema),
            call=call,
            access_descriptor=describe_access,
            # is_concurrency_safe 不传:沿用默认(排他执行)。远程副作用未知,延续
            # base.py 的保守默认最稳妥。
            # timeout_owner="tool":超时、取消和通知 server 都由 McpConnection.call 负责。
            timeout_owner="tool",
        )

    def _use_resources(self, connection: McpConnection, name: str, args: dict[str, Any], runtime: ToolRuntime) -> Any:
        if name != LIST_RESOURCES:
            return reading_result(self._call(connection, mcp_types.ReadResourceRequest(
                params=mcp_types.ReadResourceRequestParams(uri=args["uri"]),
            ), runtime))
        resources, more = self._pages(connection, mcp_types.ListResourcesRequest, "resources", runtime)
        self._offered[connection.cfg.name].update(
            item["uri"] for item in resources if isinstance(item, dict) and isinstance(item.get("uri"), str)
        )
        try:
            templates, _ = self._pages(connection, mcp_types.ListResourceTemplatesRequest, "resourceTemplates", runtime)
        except McpServerError as exc:
            if exc.reason != "tool_error":  # 没有模板的 server 可以不认识这个请求
                raise
            templates = []
        return listing_result(resources, templates, cut=more)

    def _pages(self, connection: McpConnection, request: Any, key: str, runtime: ToolRuntime) -> tuple[list[Any], bool]:
        found: list[Any] = []
        cursor, seen = None, set()
        while True:
            params = mcp_types.PaginatedRequestParams(cursor=cursor) if cursor else None
            page = self._call(connection, request(params=params), runtime)
            entries = page.get(key) if isinstance(page, dict) else None
            if not isinstance(entries, list):
                raise McpServerError("protocol", f"the server did not return a list of {key}")
            found.extend(entries)
            cursor = page.get("nextCursor")
            if not cursor or cursor in seen:
                return found[:MOST_RESOURCES], len(found) > MOST_RESOURCES
            if len(found) >= MOST_RESOURCES:
                return found[:MOST_RESOURCES], True
            seen.add(cursor)

    def get_prompt(self, server: str, name: str, arguments: dict[str, str]) -> str:
        """用户选的提示模板填好参数后的文字。失败抛 McpServerError 的文字,ValueError。"""
        connection = self._connections[server]
        try:
            raw = self._call(connection, mcp_types.GetPromptRequest(
                params=mcp_types.GetPromptRequestParams(name=name, arguments=arguments or None),
            ), ToolRuntime())
            return prompt_text(raw, connection.cfg.secrets())
        except McpServerError as exc:
            raise ValueError(str(exc)) from exc

    def _call(self, connection: McpConnection, wanted: Any, runtime: ToolRuntime) -> Any:
        if self._state != "running" or self.loop is None:
            raise McpServerError("closed", "the session is closing")
        cancelled = asyncio.Event()
        timeout = connection.cfg.timeout or self.call_timeout
        future = asyncio.run_coroutine_threadsafe(connection.call(wanted, timeout, cancelled), self.loop)
        told = False
        while True:
            try:
                return future.result(timeout=0.1)
            except FutureTimeoutError:
                if future.done():
                    raise
            if not told and runtime.is_cancelled():
                told = True
                self.loop.call_soon_threadsafe(cancelled.set)
            if self._state == "closed":
                raise McpServerError("closed", "the session is closing")

    # ---- 状态与控制 ---------------------------------------------------------

    def may_change_files(self) -> bool:
        """有没有 server 可能改项目里的文件:在本机运行的说不准,连远端的碰不到。还没同意的也算,随时可能同意。"""
        return any(
            not cfg.url or urlsplit(cfg.url).hostname in _THIS_MACHINE for cfg in self.configs if not cfg.problem
        )

    def servers(self) -> list[dict[str, Any]]:
        """每个已配置 server 的状态、工具名、失败原因(文字和代码)。

        status:connecting / connected / disconnected / failed / auth_required / untrusted。
        """
        result = []
        for cfg in self.configs:
            connection = self._connections.get(cfg.name)
            if cfg.approval and not cfg.problem:
                result.append({
                    "name": cfg.name, "status": "untrusted", "tools": [], "prompts": [], "error": None,
                    "reason": cfg.approval, "notes": [], "summary": cfg.summary,
                })
                continue
            if cfg.problem or connection is None:
                result.append({
                    "name": cfg.name, "status": "failed", "tools": [], "prompts": [],
                    "error": cfg.problem or "not started",
                    "reason": "config" if cfg.problem else "", "notes": [],
                })
                continue
            snapshot = connection.snapshot
            result.append({
                "name": cfg.name,
                "status": snapshot.status,
                "tools": [f"{MCP_TOOL_PREFIX}{cfg.name}__{item.name}" for item, _own in self._items(connection)],
                "prompts": [_prompt_row(cfg.name, prompt) for prompt in snapshot.prompts],
                "error": snapshot.error or None,
                "reason": snapshot.reason,
                "notes": list(snapshot.notes),
            })
        return result

    def reconnect(self, name: str, *, wait: bool = True) -> None:
        """断开并重新连接一个 server;``wait`` 时等到有结果。未知的名称和写错的配置抛 KeyError。"""
        connection = self._connections[name]
        assert self.loop is not None
        done = threading.Event()

        def ask() -> None:
            connection.reconnect()
            done.set()

        self.loop.call_soon_threadsafe(ask)
        done.wait(timeout=5)
        if wait:
            connection.settled.wait(timeout=connection.startup_timeout + 15)

    def shutdown(self) -> None:
        """关闭所有 session / 子进程,并停掉事件循环线程。可重复调用。"""
        with self._changed:
            if self._state in {"closing", "closed"}:
                return
            started = self.loop is not None
            self._state = "closing"
            self._changed.notify_all()
        loop, thread = self.loop, self._thread
        if not started or loop is None or thread is None:
            self._state = "closed"
            return
        for connection in self._connections.values():
            loop.call_soon_threadsafe(connection.close)
        # 各 server 并行关闭;不肯退出的进程在几秒内被强制结束。
        deadline = time.monotonic() + 12
        for run in self._runs:
            try:
                run.result(timeout=max(0.1, deadline - time.monotonic()))
            except Exception as exc:
                logger.warning("error while closing an MCP server: %s", type(exc).__name__)
        self._state = "closed"
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=5)
        if not thread.is_alive():
            loop.close()


def _prompt_row(server: str, prompt: Any) -> dict[str, Any]:
    return {
        "name": prompt.name, "command": mcp_prompt_command(server, prompt.name),
        "description": prompt.description or prompt.title or "",
        "arguments": [{"name": item.name, "required": bool(item.required)} for item in prompt.arguments or ()],
    }


def usable_schema(schema: Any) -> dict[str, Any]:
    """参数 schema 原样透传;本地校验用不了的换成开放对象,原文留给模型看,由 server 自己校验。

    用不了指:不是合法的 JSON Schema,或 $ref 指向别处(不会为它去联网)。
    """
    if not isinstance(schema, dict):
        return {"type": "object"}
    try:
        kind = jsonschema.validators.validator_for(schema)
        # 不带格式检查:它会编译 server 给的每个正则。正则在本地既不编译也不执行,见 validation.py。
        kind.check_schema(schema, format_checker=None)
        registry = referencing.Registry()
        resource = referencing.Resource.from_contents(
            schema, default_specification=referencing.jsonschema.DRAFT202012,
        )
        resolver = registry.resolver_with_root(resource)
        for reference in _references(schema):
            resolver.lookup(reference)
    except Exception:
        return {"type": "object", "x-original-schema": schema}
    return schema


def _references(value: Any) -> list[str]:
    found: list[str] = []
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            if isinstance(item.get("$ref"), str):
                found.append(item["$ref"])
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return found


__all__ = [
    "START_WAIT", "McpManager", "McpServerConfig", "filled_entry_problem", "filled_in_entry", "load_mcp_config", "load_mcp_configs", "parse_mcp_servers",
    "usable_schema",
]
