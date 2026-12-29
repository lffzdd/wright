"""A tool that sends requests with any method, for the rules about what may be sent. Wright has none itself."""

from wright.domain.model.tool import AccessTarget, ToolAccess, ToolResult
from wright.domain.model.tool_definition import ALL_ROLES, Tool
from wright.infrastructure.runtime.network import request_target


def _method(args: dict) -> str:
    return str(args.get("method", "GET")).upper()


def _operation(args: dict) -> str:
    return "network_read" if _method(args) in {"GET", "HEAD", "OPTIONS"} else "network_write"


def _request(args: dict, runtime) -> ToolResult:
    sent = {"params": args.get("params"), "headers": args.get("headers"), "json": args.get("body")}
    reply = runtime.network.request(_method(args), args["url"], operation=_operation(args), **sent)
    shown = {"status": reply.status_code, "response": reply.text}
    return ToolResult.success(shown) if reply.status_code < 400 else ToolResult.fail(f"HTTP {reply.status_code}", data=shown)


def _describe(args: dict) -> ToolAccess:
    operation, url = _operation(args), str(args.get("url", ""))
    target = request_target(_method(args), url, args.get("params"))
    return ToolAccess(
        frozenset({operation}),
        targets=(AccessTarget("url", target, operation, kind="url", http_method=_method(args)),),
        subject=url,
        risk_flags=("network_read",) if operation == "network_read" else ("network_write", "mutates_remote_state"),
        reason=f"HTTP {_method(args)} request",
    )


http_request_tool = Tool(
    name="http_request",
    roles=ALL_ROLES,
    description="Call an HTTP API.",
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string"}, "method": {"type": "string"}, "params": {"type": "object"}, "body": {},
            "headers": {"type": "object"},
        },
        "required": ["url"],
    },
    call=_request,
    access_descriptor=_describe,
    required_capabilities=frozenset({"network"}),
    approval_details=lambda args, cwd: {
        "http_method": _method(args), "http_target": args.get("url", ""),
        "header_count": len(args.get("headers") or {}), "has_body": args.get("body") not in (None, "", {}),
    },
    is_concurrency_safe=lambda args: _method(args) in {"GET", "HEAD"},
)
