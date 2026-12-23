"""Which remote addresses a push may go to, and what they point at."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from ...domain.model.publication import PublicationError

_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?")
_USER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_SCP = re.compile(r"(?:(?P<user>[^@/:]+)@)?(?P<host>[^@/:]+):(?P<path>[^:@][^@]*)")
# Tokens are pasted into addresses as a password or as a bare user name.
_PASSWORD = re.compile(r"//[^/@]*:[^/@]*@")
_TOKEN_USER = re.compile(r"(?i)(gh[a-z]_|github_pat_|glpat-|x-access-token|x-oauth|oauth2).*|.{30,}")
_SLUG = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class RemoteAddress:
    url: str
    host: str
    port: int
    path: str

    @property
    def slug(self) -> str:
        """``owner/name`` on a GitHub host."""
        value = self.path.strip("/").removesuffix(".git")
        if not _SLUG.fullmatch(value) or "." not in self.host:
            raise PublicationError(f"{self.url} is not the address of a GitHub repository, so no pull request can be opened there")
        return value

    @property
    def web_host(self) -> str:
        return "github.com" if self.host == "ssh.github.com" else self.host


def refuse_embedded_credential(url: str) -> None:
    """Such an address would put a secret on the approval card and in the transcript."""
    user = urlsplit(url).username if "://" in url and url.isprintable() else ""
    if _PASSWORD.search(url) or (user and _TOKEN_USER.fullmatch(user)):
        raise PublicationError(
            "The remote address contains a password or token, so Wright does not use it. "
            "Ask the user to remove it from the address (git remote set-url) and sign in with "
            "a credential helper, SSH or `gh auth login` instead"
        )


def parse_address(url: str) -> RemoteAddress:
    """Accept HTTPS and SSH only: other transports run programs or stay on this machine."""
    if not url or not url.isascii() or not url.isprintable() or any(char in url for char in " \\\"'`"):
        raise PublicationError("The remote address contains characters that are not allowed")
    try:
        refuse_embedded_credential(url)
        if "://" in url:
            parts = urlsplit(url)
            scheme, user, host, path = parts.scheme, parts.username, parts.hostname or "", parts.path
            port = parts.port or {"https": 443, "ssh": 22}.get(scheme, 0)
            if parts.query or parts.fragment:
                raise ValueError("query")
        else:
            match = _SCP.fullmatch(url)
            if match is None:
                raise ValueError("scheme")
            scheme, user, host, path, port = "ssh", match["user"], match["host"].lower(), match["path"], 22
    except ValueError:
        scheme, user, host, path, port = "", None, "", "", 0
    if (scheme not in {"https", "ssh"} or not _HOST.fullmatch(host) or not path.strip("/")
            or path.startswith("-") or (user is not None and not _USER.fullmatch(user))):
        raise PublicationError(f"Wright only pushes to https:// and SSH addresses, not to {url}")
    return RemoteAddress(url, host, port, path)


__all__ = ["RemoteAddress", "parse_address", "refuse_embedded_credential"]
