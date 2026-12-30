"""Rules about MCP servers that hold on every side: names, configuration and secrets.

MCP tools are named ``mcp__{server}__{tool}`` when they are registered.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from collections.abc import Iterable, Mapping, Sequence
from typing import Any
from urllib.parse import unquote_plus, urlsplit

from ..policy.memory.secrets import find_secrets, mask_secrets

MCP_TOOL_PREFIX = "mcp__"
MCP_TRANSPORTS = ("stdio", "http", "sse")
REDACTED = "[redacted]"

_SECRET_NAME = re.compile(r"key|token|secret|passw|pwd|auth|credential|cookie|signature", re.IGNORECASE)
_NOT_SECRET_NAME = re.compile(r"(?:file|path|dir|mode|type|name)$", re.IGNORECASE)
_NAMED_VALUE = re.compile(r"(-{0,2}[A-Za-z][\w.-]*)=(.+)", re.DOTALL)


def mcp_server_of(tool_name: str, servers: Iterable[str] = ()) -> str | None:
    """The server a tool belongs to.

    ``servers`` are the known names; with them a server name that itself holds
    ``__`` is read correctly.
    """
    if not tool_name.startswith(MCP_TOOL_PREFIX):
        return None
    known = [name for name in servers if tool_name.startswith(f"{MCP_TOOL_PREFIX}{name}__")]
    if known:
        return max(known, key=len)
    server, separator, tool = tool_name[len(MCP_TOOL_PREFIX):].partition("__")
    return server if separator and server and tool else None


def mcp_prompt_command(server: str, prompt: str) -> str:
    """What a person types for a prompt of a server."""
    return "/" + re.sub(r"[^\w-]", "_", f"{MCP_TOOL_PREFIX}{server}__{prompt}").lower()


def mcp_prompt_usage(prompt: Mapping[str, Any]) -> str:
    """The command and its arguments, optional ones in brackets."""
    return " ".join([prompt["command"], *(
        item["name"].upper() if item["required"] else f"[{item['name'].upper()}]" for item in prompt["arguments"]
    )])


def mcp_prompt_arguments(text: str, names: Sequence[str]) -> dict[str, str]:
    """The words after the command as arguments: ``name=value`` by name, the rest in order.

    What is left over belongs to the last one, so a sentence needs no quotes.
    """
    words = re.findall(r"""(?:[^\s"']+|"[^"]*"|'[^']*'|["'])+""", text) or text.split()
    given: dict[str, str] = {}
    loose: list[str] = []
    for word in words:
        name, equals, value = word.partition("=")
        if equals and name in names and name not in given:
            given[name] = _unquoted(value)
        else:
            loose.append(word)
    free = [name for name in names if name not in given]
    for index, name in enumerate(free):
        if index < len(loose):
            given[name] = _unquoted(loose[index]) if index < len(free) - 1 or len(loose) == len(free) else " ".join(loose[index:])
    return given


def _unquoted(word: str) -> str:
    return word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in "\"'" else word


def mcp_tool_enabled(tool_name: str, disabled_servers: Iterable[str]) -> bool:
    """False only for a tool of a server the conversation turned off.

    Where two server names overlap (``a`` and ``a__b``), turning off the
    shorter one also refuses the longer one's tools rather than letting any through.
    """
    return not any(tool_name.startswith(f"{MCP_TOOL_PREFIX}{name}__") for name in disabled_servers)


def mcp_transport(entry: Mapping[str, Any]) -> str:
    """``stdio``, ``http`` or ``sse``; ``unknown`` when the entry does not say."""
    kind = entry.get("type")
    if kind == "streamable-http":
        return "http"
    if kind is not None:
        return str(kind) if kind in MCP_TRANSPORTS else "unknown"
    return "stdio" if entry.get("command") else "http" if entry.get("url") else "unknown"


def mcp_fingerprint(entry: object) -> str:
    """Stands for what an entry runs or contacts. Switching it on or off does not change that."""
    if isinstance(entry, Mapping):
        entry = {key: value for key, value in entry.items() if key != "enabled"}
    return hashlib.sha256(json.dumps(entry, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def mcp_entry_problem(entry: object) -> str | None:
    """What is wrong with one ``mcpServers`` entry, starting with the field; None when it can be used."""
    if not isinstance(entry, Mapping):
        return "must be an object"
    transport = mcp_transport(entry)
    if transport == "unknown":
        if entry.get("type") is not None:
            return f"type: {str(entry['type'])[:40]!r} is not supported; use stdio, http or sse"
        return "set a command for a local server or a url for a remote one"
    if transport == "stdio":
        command = entry.get("command")
        if not isinstance(command, str) or not command.strip():
            return "command: must be the program to start, as text"
        args = entry.get("args")
        if args is not None and not isinstance(args, list):
            return "args: must be a list of strings"
        for index, item in enumerate(args or ()):
            if not isinstance(item, str):
                return f"args[{index}]: must be text in quotes"
        values = "env"
    else:
        url = entry.get("url")
        if not isinstance(url, str) or not re.match(r"https?://[^\s/]|\$\{", url):
            return "url: must start with http:// or https://"
        values = "headers"
    pairs = entry.get(values)
    if pairs is not None and not isinstance(pairs, Mapping):
        return f"{values}: must be an object of names and values"
    for name, value in (pairs or {}).items():
        if not isinstance(value, str):
            return f"{values}.{name}: must be text in quotes"
    if not isinstance(entry.get("enabled", True), bool):
        return "enabled: must be true or false"
    for name in ("timeout", "startup_timeout"):
        value = entry.get(name)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 86_400):
            return f"{name}: must be a number of seconds above 0"
    return None


def is_secret_name(name: str) -> bool:
    """Whether a field of this name usually holds a credential."""
    return bool(_SECRET_NAME.search(name)) and not _NOT_SECRET_NAME.search(name)


def mask_mcp_args(args: Sequence[str]) -> list[str]:
    """Arguments as they may be shown: values of ``--token X``, ``--token=X`` and ``TOKEN=X`` are hidden."""
    shown: list[str] = []
    expects_value = False
    for item in args:
        named = _NAMED_VALUE.fullmatch(item)
        if expects_value and not item.startswith("-"):
            shown.append(REDACTED)
        elif named and is_secret_name(named[1]):
            shown.append(f"{named[1]}={REDACTED}")
        else:
            shown.append(mask_mcp_url(item) if "://" in item else mask_secrets(item))
        expects_value = item.startswith("-") and "=" not in item and is_secret_name(item)
    return shown


def _url_secrets(url: str) -> list[str]:
    """Raw spans of a URL that hold a credential: the password and secret-looking query values."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return []
    found = []
    credentials, at, _host = parts.netloc.rpartition("@")
    if at:
        # A bare user part ("https://TOKEN@host") is a credential as well.
        found.append(credentials.partition(":")[2] or credentials)
    for pair in parts.query.split("&"):
        name, _, value = pair.partition("=")
        if value and is_secret_name(unquote_plus(name)):
            found.append(value)
    return found


def mask_mcp_url(url: str) -> str:
    for value in _url_secrets(url):
        url = url.replace(value, REDACTED)
    return mask_secrets(url)


def mcp_entry_summary(entry: Mapping[str, Any]) -> str:
    """The command an entry runs or the address it contacts, as the file says it but without credentials."""
    names = [str(name) for group in ("env", "headers") for name in (entry.get(group) or {})]
    target = mask_mcp_url(entry["url"]) if entry.get("url") else shlex.join(
        [str(entry.get("command") or ""), *mask_mcp_args(entry.get("args") or ())],
    )
    return f"{target} ({', '.join(names)})" if names else target


def mcp_secrets(entry: Mapping[str, Any]) -> tuple[str, ...]:
    """Configured values that must not appear in logs, errors or tool output, longest first."""
    found: set[str] = set()
    env, headers = entry.get("env"), entry.get("headers")
    for name, value in (env.items() if isinstance(env, Mapping) else ()):
        if is_secret_name(str(name)) or find_secrets(str(value)):
            found.add(str(value))
    for value in (headers.values() if isinstance(headers, Mapping) else ()):
        # "Bearer X" and "Basic X": the server may echo only the second part.
        found.update((str(value), str(value).rpartition(" ")[2]))
    args = [str(item) for item in entry.get("args") or ()] if isinstance(entry.get("args"), list) else []
    for item, shown in zip(args, mask_mcp_args(args), strict=True):
        if shown == REDACTED:
            found.add(item)
        elif shown.endswith(f"={REDACTED}") and "://" not in item:
            found.add(item.partition("=")[2])
        elif "://" in item:
            found.update(_url_secrets(item))
    for value in _url_secrets(str(entry.get("url") or "")):
        found.update((value, unquote_plus(value)))
    # Very short values ("1", "yes") would blot out ordinary text.
    return tuple(sorted((value for value in found if len(value) >= 6), key=len, reverse=True))


def redact(text: str, secrets: Iterable[str]) -> str:
    for value in secrets:
        text = text.replace(value, REDACTED)
    return text


__all__ = [
    "MCP_TOOL_PREFIX", "MCP_TRANSPORTS", "REDACTED", "mask_mcp_args", "mask_mcp_url", "mcp_entry_problem", "mcp_entry_summary", "mcp_fingerprint",
    "mcp_prompt_arguments", "mcp_prompt_command", "mcp_prompt_usage", "mcp_secrets", "mcp_server_of", "mcp_tool_enabled", "mcp_transport", "redact",
]
