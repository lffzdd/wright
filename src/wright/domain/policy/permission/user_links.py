"""What a link in the user's own message lets the agent read.

Whoever writes "read https://example.com/post" has answered the question
whether it may be read. The answer covers that address and no other one on the
site: a page may hold instructions of a stranger, and an address the agent
makes up can carry data to whoever runs the site. A link to a repository on a
code hosting service covers the repository, and lets commands reach the
service, so that it can be cloned.

A page on this computer counts as well. One in the user's own network does not:
the address of a router or a cloud service tells little about what opening it does.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import unquote, urlsplit

from .hosts import ip_literal, is_private_literal, normalize_host

# The service, and the hosts that hand out what its repositories contain.
_CODE_HOSTS: dict[str, frozenset[str]] = {
    "github.com": frozenset({
        "github.com", "api.github.com", "codeload.github.com", "raw.githubusercontent.com",
        "objects.githubusercontent.com", "release-assets.githubusercontent.com", "github-cloud.githubusercontent.com",
    }),
    "gitlab.com": frozenset({"gitlab.com"}),
    "bitbucket.org": frozenset({"bitbucket.org"}),
    "codeberg.org": frozenset({"codeberg.org"}),
    "gitee.com": frozenset({"gitee.com"}),
}
# Before the owner and the name of a repository, on hosts that also serve it.
_REPOSITORY_PATHS = {"raw.githubusercontent.com": (), "api.github.com": ("repos",), "codeload.github.com": ()}
_REST = r"[^\s<>\"'`|\\^{}\[\]，。；：、！？（）【】《》「」“”‘’]"
# Without a scheme: example.com, example.com/post or localhost:3000. A name before
# or after @ is part of a mail address, one after a slash part of a path.
_LINK = re.compile(
    rf"https?://{_REST}+"
    r"|(?<![a-z0-9_.@/:\\-])(?:localhost:\d+|(?:[a-z0-9-]+\.)+(?P<ending>[a-z]{2,})(?::\d+)?)(?![a-z0-9_@-]|\.[a-z0-9])"
    rf"(?:/{_REST}*)?",
    re.IGNORECASE,
)
# Endings of domains that a name in a conversation about code has as a file.
_FILE_ENDINGS = frozenset({
    "bz", "cab", "cc", "cpp", "gz", "java", "md", "mk", "ml", "mm", "mov", "pl", "ps", "py", "rs", "sh", "so", "vi", "zip",
})


def links_in(texts: Iterable[str]) -> tuple[str, ...]:
    """The web addresses in what the user wrote, without the punctuation that follows them."""
    found: dict[str, None] = {}
    for text in texts:
        for match in _LINK.finditer(text):
            if (match["ending"] or "").lower() in _FILE_ENDINGS:
                continue
            link = match[0].rstrip(".,;:!?*_~")
            while link.endswith(")") and link.count(")") > link.count("("):
                link = link[:-1].rstrip(".,;:!?*_~")
            found[link if "://" in link else f"https://{link}"] = None
    return tuple(found)


def is_named_link(url: str, links: Iterable[str]) -> bool:
    """Whether reading ``url`` is what one of the user's ``links`` asks for."""
    wanted = _parts(url)
    if wanted is None:
        return False
    host, path, _ = wanted
    before = _REPOSITORY_PATHS.get(host, ())
    segments = tuple(path.split("/")[1:])
    inside = segments[len(before):] if segments[:len(before)] == before else ()
    for link in links:
        named = _parts(link)
        if named is None:
            continue
        if named == wanted:
            return True
        repository = _repository(named)
        if repository is not None and host in _CODE_HOSTS[repository[0]] and _names(inside) == repository[1]:
            return True
    return False


def code_hosts_of(links: Iterable[str]) -> frozenset[str]:
    """Hosts that commands need to download the repositories the user linked to."""
    repositories = [_repository(parts) for link in links if (parts := _parts(link)) is not None]
    return frozenset().union(*(_CODE_HOSTS[found[0]] for found in repositories if found is not None))


def _parts(url: str) -> tuple[str, str, str] | None:
    """Host with its port, path and query; None for an address that no link may open."""
    try:
        split = urlsplit(url.strip())
        host, port = normalize_host(split.hostname or ""), split.port
    except ValueError:
        return None
    if split.scheme.lower() not in {"http", "https"} or host is None or _in_own_network(host) or split.username or split.password:
        return None
    if any(part in {".", ".."} for part in unquote(split.path).replace("\\", "/").split("/")):
        return None
    host = host.removeprefix("www.")
    return host if port in {None, 80, 443} else f"{host}:{port}", split.path.rstrip("/"), split.query


def _in_own_network(host: str) -> bool:
    ip = ip_literal(host)
    here = host == "localhost" or host.endswith(".localhost") or (ip is not None and ip.is_loopback)
    return is_private_literal(host) and not here


def _repository(parts: tuple[str, str, str]) -> tuple[str, tuple[str, str]] | None:
    host, path, _ = parts
    names = _names(tuple(path.split("/")[1:])) if host in _CODE_HOSTS else None
    return (host, names) if names is not None else None


def _names(segments: tuple[str, ...]) -> tuple[str, str] | None:
    """Owner and name, as every address of a repository starts."""
    if len(segments) < 2 or not segments[0] or not segments[1]:
        return None
    return segments[0].lower(), segments[1].lower().removesuffix(".git")
