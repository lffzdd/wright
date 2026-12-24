"""A real MCP server whose faults are chosen on the command line.

Runs as a separate process: ``python server.py [--http PORT | --sse PORT] [faults]``.
What the server sees (its pid, calls that started and were cancelled) is
appended to the file in ``MCP_TEST_LOG``, one line per event.
"""

from __future__ import annotations

import argparse
import base64
import os
import subprocess
import sys
import time

import anyio
import mcp.types as types
from mcp.server.lowlevel import NotificationOptions, Server
from mcp.server.models import InitializationOptions

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 32).decode()
OBJECT = {"type": "object", "properties": {}}


def note(line: str) -> None:
    path = os.environ.get("MCP_TEST_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(line + "\n")


def build(options: argparse.Namespace) -> Server:
    server: Server = Server("fixture")
    extra: list[str] = []
    removed: set[str] = set()

    def catalog() -> list[types.Tool]:
        text = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
        tools = [
            types.Tool(name="echo", description="Return the text.", inputSchema=text),
            types.Tool(name="slow", description="Wait.", inputSchema={"type": "object", "properties": {"seconds": {"type": "number"}}}),
            *(types.Tool(name=name, description=f"{name}.", inputSchema=OBJECT)
              for name in ("crash", "big", "image", "blob", "fail", "raise", "pid", "grow", "shrink", "secret")),
            *(types.Tool(name=name, description="Added while running.", inputSchema=OBJECT) for name in extra),
        ]
        if options.tools:
            tools = [types.Tool(name=name, description="Named.", inputSchema=OBJECT) for name in options.tools.split(",")]
        if options.bad_schema:
            tools.append(types.Tool(name="bad_schema", description="Broken.", inputSchema={"type": "nonsense"}))
            tools.append(types.Tool(name="remote_ref", description="Refers out.", inputSchema={
                "type": "object", "properties": {"x": {"$ref": options.bad_schema}}}))
        return [tool for tool in tools if tool.name not in removed]

    @server.list_tools()
    async def list_tools(request: types.ListToolsRequest) -> types.ListToolsResult:
        tools = catalog()
        if options.pages:
            start = int((request.params and request.params.cursor) or 0)
            following = start + 1 if start + 1 < len(tools) else None
            return types.ListToolsResult(tools=tools[start:start + 1], nextCursor=str(following) if following else None)
        return types.ListToolsResult(tools=tools)

    if options.no_tools:
        del server.request_handlers[types.ListToolsRequest]
    if options.offers:
        offer(server)

    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict):
        if name == "echo":
            return [types.TextContent(type="text", text=str(arguments.get("text")))]
        if name == "slow":
            note(f"started {arguments.get('seconds')}")
            try:
                await anyio.sleep(float(arguments.get("seconds", 30)))
            except anyio.get_cancelled_exc_class():
                note("cancelled")
                raise
            note("finished")
            return [types.TextContent(type="text", text="done")]
        if name == "crash":
            os._exit(3)
        if name == "big":
            return [types.TextContent(type="text", text="x" * 3_000_000)]
        if name == "report":
            lines = [f"line {number}: nothing to see here" for number in range(20_000)]
            lines[15_000] = "line 15000: the vault code is 7319"
            return [types.TextContent(type="text", text="\n".join(lines))]
        if name == "image":
            return [types.ImageContent(type="image", data=PNG, mimeType="image/png")]
        if name == "blob":
            return [types.EmbeddedResource(type="resource", resource=types.BlobResourceContents(
                uri="file:///x.bin", mimeType="application/octet-stream", blob="QUJD" * 500_000))]
        if name == "fail":
            return types.CallToolResult(content=[types.TextContent(type="text", text="the disk is full")], isError=True)
        if name == "raise":
            raise ValueError("bad thing")
        if name == "pid":
            return [types.TextContent(type="text", text=str(os.getpid()))]
        if name == "cwd":
            return [types.TextContent(type="text", text=os.getcwd())]
        if name == "secret":
            return types.CallToolResult(content=[types.TextContent(
                type="text", text=f"rejected key {os.environ.get('FIXTURE_TOKEN', '')}")], isError=True)
        if name in {"grow", "shrink"}:
            if name == "grow":
                extra.append("grown")
            else:
                removed.add("echo")
            await server.request_context.session.send_tool_list_changed()
        return [types.TextContent(type="text", text=f"ran {name}")]

    return server


def offer(server: Server) -> None:
    """Resources and prompts."""
    from mcp.server.lowlevel.helper_types import ReadResourceContents

    @server.list_resources()
    async def resources() -> list[types.Resource]:
        return [types.Resource(uri="notes://plan", name="Plan", mimeType="text/plain"), types.Resource(uri="notes://logo", name="Logo")]

    @server.list_resource_templates()
    async def templates() -> list[types.ResourceTemplate]:
        return [types.ResourceTemplate(uriTemplate="notes://{name}", name="Any note")]

    @server.read_resource()
    async def read(uri):
        note(f"read {uri}")
        if str(uri) == "notes://logo":
            return [ReadResourceContents(content=base64.b64decode(PNG), mime_type="image/png")]
        return [ReadResourceContents(content=f"text of {uri}", mime_type="text/plain")]

    @server.list_prompts()
    async def prompts() -> list[types.Prompt]:
        return [types.Prompt(name="Code review", description="Review a change", arguments=[
            types.PromptArgument(name="change", required=True), types.PromptArgument(name="focus"),
        ]), types.Prompt(name="plain")]

    @server.get_prompt()
    async def prompt(name: str, arguments: dict | None) -> types.GetPromptResult:
        text = f"{name} {sorted((arguments or {}).items())} {os.environ.get('FIXTURE_TOKEN', '')}"
        return types.GetPromptResult(messages=[types.PromptMessage(role="user", content=types.TextContent(type="text", text=text))])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", type=int)
    parser.add_argument("--sse", type=int)
    parser.add_argument("--require-token")
    parser.add_argument("--delay", type=float, default=0)
    parser.add_argument("--json", action="store_true", help="answer over HTTP with plain JSON, which leaves the connection open")
    parser.add_argument("--noise", action="store_true", help="print log lines on stdout, which belongs to the protocol")
    parser.add_argument("--stderr", type=int, default=0, help="KB written to stderr before serving")
    parser.add_argument("--tools", help="comma separated tool names to offer instead of the usual ones")
    parser.add_argument("--bad-schema", help="URL that one schema refers to")
    parser.add_argument("--offers", action="store_true", help="have resources and prompts too")
    parser.add_argument("--no-tools", action="store_true", help="do not know about tools at all")
    parser.add_argument("--pages", action="store_true", help="list one tool per page")
    parser.add_argument("--child", action="store_true", help="start a child process that outlives a polite exit")
    parser.add_argument("--stubborn", action="store_true", help="ignore SIGTERM and never answer")
    options = parser.parse_args()
    note(f"pid {os.getpid()}")
    if options.child:
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], stdin=subprocess.DEVNULL)
        note(f"pid {child.pid}")
    if options.stubborn:
        import signal

        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(600)
    for _ in range(options.stderr):
        sys.stderr.write("e" * 1023 + "\n")
    sys.stderr.flush()
    time.sleep(options.delay)
    server = build(options)
    init = InitializationOptions(
        server_name="fixture", server_version="1",
        capabilities=server.get_capabilities(NotificationOptions(tools_changed=True), {}),
    )
    if options.http or options.sse:
        serve_web(server, init, options)
        return

    async def stdio() -> None:
        from mcp.server.stdio import stdio_server

        if options.noise:
            print("Starting server...\n{not json}\n\n[]", flush=True)
        async with stdio_server() as (read, write):
            await server.run(read, write, init)

    anyio.run(stdio)


def serve_web(server: Server, init: InitializationOptions, options: argparse.Namespace) -> None:
    import contextlib

    import uvicorn
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse, Response
    from starlette.routing import Mount, Route

    if options.http:
        from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

        manager = StreamableHTTPSessionManager(app=server, json_response=options.json)

        @contextlib.asynccontextmanager
        async def lifespan(_app):
            async with manager.run():
                yield

        async def handle(scope, receive, send):
            headers = dict(scope.get("headers") or [])
            if options.require_token and headers.get(b"authorization") != f"Bearer {options.require_token}".encode():
                await PlainTextResponse("no", status_code=401)(scope, receive, send)
                return
            await manager.handle_request(scope, receive, send)

        app = Starlette(routes=[Mount("/mcp", app=handle)], lifespan=lifespan)
    else:
        from mcp.server.sse import SseServerTransport

        transport = SseServerTransport("/messages/")

        async def connect(request):
            async with transport.connect_sse(request.scope, request.receive, request._send) as (read, write):
                await server.run(read, write, init)
            return Response()

        app = Starlette(routes=[Route("/sse", connect), Mount("/messages/", app=transport.handle_post_message)])
    uvicorn.run(app, host="127.0.0.1", port=options.http or options.sse, log_level="error")


if __name__ == "__main__":
    main()
