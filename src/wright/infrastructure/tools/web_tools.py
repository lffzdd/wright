from typing import Any
from urllib.parse import urlsplit

from ...domain.model.tool import AccessTarget, ToolAccess, ToolResult
from ...domain.model.tool_definition import ALL_ROLES, Tool
from ..runtime.network import request_target

MAX_RESPONSE_CHARS = 20_000
# What a caller of an API acts on; the rest of the headers would only cost room.
_SHOWN_HEADERS = ("location", "link", "retry-after")
_TEXT_TYPES = ("json", "xml", "javascript", "x-www-form-urlencoded", "yaml", "graphql")


def _is_text(content_type: str, content: bytes) -> bool:
    if content_type.startswith("text/") or any(name in content_type for name in _TEXT_TYPES):
        return True
    return not content_type and b"\0" not in content[:1000]


def _shown_response(resp) -> dict[str, Any]:
    content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
    shown: dict[str, Any] = {
        "status": resp.status_code,
        **{name: resp.headers[name] for name in _SHOWN_HEADERS if name in resp.headers},
    }
    if not _is_text(content_type, resp.content):
        note = "not text, so not shown; download it with a shell command if it is needed"
        return {**shown, "response": "", "content_type": content_type, "bytes": len(resp.content), "note": note}
    text = resp.text
    if len(text) > MAX_RESPONSE_CHARS:
        note = "only the start is shown; ask for less, or save it with a shell command and search the file"
        return {**shown, "response": text[:MAX_RESPONSE_CHARS], "truncated": True, "chars": len(text), "note": note}
    if "json" in content_type:
        try:
            return {**shown, "response": resp.json()}
        except ValueError:
            pass
    return {**shown, "response": text}


def http_request(
    url: str,
    method: str = "GET",
    params: dict | None = None,
    body: dict | list | str | None = None,
    headers: dict | None = None,
    timeout: int = 20,
    *, network,
):
    kwargs: dict[str, Any] = {"params": params, "headers": headers, "timeout": timeout}
    if isinstance(body, str):
        kwargs["content"] = body
    elif body is not None:
        kwargs["json"] = body

    operation = "network_read" if method.upper() in {"GET", "HEAD", "OPTIONS"} else "network_write"
    resp = network.request(method, url, operation=operation, **kwargs)
    shown = _shown_response(resp)
    if resp.status_code >= 400:
        # What was wrong with the request is said in the body.
        return ToolResult.fail(
            f"HTTP {resp.status_code} {resp.reason_phrase}".rstrip(), data=shown,
            code="error.web_status", params={"host": urlsplit(url).hostname, "status": resp.status_code},
        )
    return ToolResult.success(shown)


def _describe_http_request(args: dict) -> ToolAccess:
    method = str(args.get("method", "GET")).upper()
    operation = "network_read" if method in {"GET", "HEAD", "OPTIONS"} else "network_write"
    flags = ("network_read",) if operation == "network_read" else (
        "network_write", "mutates_remote_state"
    )
    url = str(args.get("url", ""))
    return ToolAccess(
        frozenset({operation}),
        targets=(AccessTarget("url", request_target(method, url, args.get("params")), operation, kind="url", http_method=method),),
        subject=url,
        risk_flags=flags,
        reason=f"HTTP {method} request",
    )


http_request_tool = Tool(
    name="http_request",
    roles=ALL_ROLES,
    description=(
        "Call an HTTP API with a custom method, headers, or body. "
        "Returns the status and the response, of a failed request too; redirects are not followed. "
        "Use web_fetch to read a web page as readable text."
    ),
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "The URL to request"},
            "method": {
                "type": "string",
                "description": "HTTP method (GET, POST, etc.)",
                "default": "GET",
            },
            "params": {
                "type": "object",
                "description": "Query parameters for GET requests",
            },
            "body": {
                "description": "Request body: an object or a list is sent as JSON, a string as it is",
            },
            "headers": {
                "type": "object",
                "description": "HTTP headers",
            },
            "timeout": {"type": "integer", "minimum": 1, "maximum": 300, "description": "Seconds to wait, 20 by default"},
        },
        "required": ["url"],
    },
    call=lambda args, runtime: http_request(**args, network=runtime.network),
    access_descriptor=_describe_http_request,
    required_capabilities=frozenset({"network"}),
    approval_details=lambda args, cwd: {"http_method": str(args.get("method", "GET")).upper(), "http_target": args.get("url", ""), "header_count": len(args.get("headers") or {}), "has_body": args.get("body") not in (None, "", {})},
    is_concurrency_safe=lambda args: str(args.get("method", "GET")).upper()
    in {"GET", "HEAD"},
)
