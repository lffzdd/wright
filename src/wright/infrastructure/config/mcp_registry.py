"""Search the public registry of MCP servers and say how each could be added.

Anyone can list a server there, so all of it is untrusted text: only the
expected kinds of values pass, and a server is offered only when the whole way
to start it is understood.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from ...common.errors import coded
from ...core.lazy_import import lazy_module

httpx = lazy_module("httpx")

REGISTRY = "https://registry.modelcontextprotocol.io/v0/servers"
PAGE = 30
_TIMEOUT = 15
_PACKAGE = {
    "npm": re.compile(r"(?:@[a-z0-9._~-]+/)?[a-z0-9._~-]+", re.IGNORECASE),
    "pypi": re.compile(r"[a-z0-9][a-z0-9._-]*", re.IGNORECASE),
    "oci": re.compile(r"[a-z0-9][a-z0-9._/:@-]*", re.IGNORECASE),
}
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+_-]*")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_VARIABLE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_-]*)\}")


class McpRegistryError(ValueError):
    """The registry could not be searched."""


class _Unclear(Exception):
    """A way to start a server that is not understood; it is not offered."""


def search_registry(query: str) -> list[dict[str, Any]]:
    try:
        answer = httpx.get(REGISTRY, params={"search": query, "limit": PAGE, "version": "latest"}, timeout=_TIMEOUT, follow_redirects=True)
        answer.raise_for_status()
        rows = answer.json()["servers"]
        servers = [_server(row) for row in rows if isinstance(row, dict)]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise coded(McpRegistryError(f"the MCP registry could not be searched: {exc}"), "error.mcp_registry", reason=exc) from exc
    return [server for server in servers if server is not None]


def _server(row: Mapping[str, Any]) -> dict[str, Any] | None:
    data = row.get("server")
    state = (row.get("_meta") or {}).get("io.modelcontextprotocol.registry/official") or {}
    if not isinstance(data, dict) or state.get("status", "active") != "active":
        return None
    name = _text(data.get("name"), 200)
    offer = _offer(data)
    if not name or offer is None:
        return None
    namespace, _, short = name.rpartition("/")
    return {
        "id": name, "title": _text(data.get("title"), 80) or short, "publisher": _publisher(namespace),
        "description": _text(data.get("description"), 300), "website": _website(data), **offer,
    }


def _publisher(namespace: str) -> str:
    """The registry checks that whoever lists ``com.example/x`` holds that domain, or that account of GitHub."""
    if namespace.startswith("io.github."):
        return f"github.com/{namespace.removeprefix('io.github.')}"
    return ".".join(reversed(namespace.split(".")))


def _website(data: Mapping[str, Any]) -> str:
    repository = data.get("repository")
    for address in (repository.get("url") if isinstance(repository, dict) else "", data.get("websiteUrl")):
        if isinstance(address, str) and address.startswith("https://") and len(address) <= 500:
            return address
    return ""


def _offer(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """The first way to add it that is understood; an address runs nothing here, so those come first."""
    for key, read in (("remotes", _remote), ("packages", _package)):
        for item in data.get(key) or ():
            try:
                return read(item)
            except (_Unclear, AttributeError, TypeError, KeyError):
                continue
    return None


class _Inputs:
    """What the person has to fill in. ``{{0}}`` in a value stands for the first of them."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def ask(self, name: str, spec: Mapping[str, Any]) -> str:
        choices = spec.get("choices")
        self.rows.append({
            "name": name[:100], "description": _text(spec.get("description"), 300), "required": spec.get("isRequired") is True,
            "secret": spec.get("isSecret") is True, "default": _text(spec.get("default"), 500),
            "choices": [str(item)[:200] for item in choices][:50] if isinstance(choices, list) else [],
        })
        return f"{{{{{len(self.rows) - 1}}}}}"

    def value(self, name: str, spec: Mapping[str, Any]) -> str:
        """A fixed value, perhaps with parts to fill in, or a question for all of it."""
        fixed = spec.get("value")
        if not isinstance(fixed, str) or not fixed:
            return self.ask(name, spec)
        variables = spec.get("variables")
        variables = variables if isinstance(variables, dict) else {}

        def fill(match: re.Match[str]) -> str:
            part = variables.get(match[1])
            part = part if isinstance(part, dict) else {}
            # Without a description of its own, the part is as secret and as needed as the whole.
            return self.ask(match[1], {"description": spec.get("description"), "isRequired": spec.get("isRequired"),
                                       "isSecret": spec.get("isSecret"), **part})

        if "{{" in fixed or "${" in fixed:
            raise _Unclear
        return _VARIABLE.sub(fill, fixed)


def _remote(item: Mapping[str, Any]) -> dict[str, Any]:
    inputs = _Inputs()
    transport = {"streamable-http": "http", "sse": "sse"}[item["type"]]
    url = inputs.value("url", {"value": item["url"], "variables": item.get("variables"), "isRequired": True})
    address = urlsplit(url)
    if address.scheme != "https" or not address.hostname or "{" in address.netloc or re.search(r"\s", url):
        raise _Unclear
    return {"transport": transport, "url": url, "command": "", "args": [], "env": {}, "headers": _named(inputs, item.get("headers")),
            "inputs": inputs.rows}


def _package(item: Mapping[str, Any]) -> dict[str, Any]:
    kind, name = item["registryType"], item["identifier"]
    version = item.get("version") or ""
    if (item.get("transport") or {}).get("type") != "stdio" or _PACKAGE[kind].fullmatch(name) is None or (version and _VERSION.fullmatch(version) is None):
        raise _Unclear
    # A package of another registry than the usual one would be looked up under the same name in the wrong place.
    if item.get("registryBaseUrl") not in (None, "", "https://registry.npmjs.org", "https://pypi.org", "https://docker.io", "https://ghcr.io"):
        raise _Unclear
    inputs = _Inputs()
    env = _named(inputs, item.get("environmentVariables"))
    before, after = _arguments(inputs, item.get("runtimeArguments")), _arguments(inputs, item.get("packageArguments"))
    if kind == "npm":
        command, start = "npx", [["-y"], *before, [f"{name}@{version}" if version else name]]
    elif kind == "pypi":
        command, start = "uvx", [*before, [f"{name}=={version}" if version else name]]
    else:
        image = name if not version or re.search(r"[:@][^/]*$", name) else f"{name}:{version}"
        command, start = "docker", [["run", "-i", "--rm"], *(["-e", key] for key in env), *before, [image]]
    return {"transport": "stdio", "url": "", "command": command, "args": [*start, *after], "env": env, "headers": {}, "inputs": inputs.rows}


def _named(inputs: _Inputs, rows: Any) -> dict[str, str]:
    found = {}
    for row in rows or ():
        if _NAME.fullmatch(row["name"]) is None:
            raise _Unclear
        found[row["name"]] = inputs.value(row["name"], row)
    return found


def _arguments(inputs: _Inputs, rows: Any) -> list[list[str]]:
    """Groups that belong together: an option goes when its value is left empty."""
    groups = []
    for row in rows or ():
        name = row.get("name") or ""
        if row["type"] == "positional":
            groups.append([inputs.value(row.get("valueHint") or "argument", row)])
        elif row["type"] == "named" and re.fullmatch(r"-{1,2}[A-Za-z0-9][A-Za-z0-9_-]*", name):
            bare = not row.get("value") and not any(row.get(key) for key in ("description", "default", "isRequired", "choices", "valueHint"))
            groups.append([name] if bare else [name, inputs.value(name.lstrip("-"), row)])
        else:
            raise _Unclear
    return groups


def _text(value: object, limit: int) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


__all__ = ["McpRegistryError", "search_registry"]
