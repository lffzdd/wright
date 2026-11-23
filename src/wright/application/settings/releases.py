"""Read the official Wright release metadata from the fixed upstream repository."""

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from packaging.version import InvalidVersion, Version

from ... import __version__

_RELEASE = "https://api.github.com/repos/lffzdd/wright/releases/latest"


class ReleaseCheckError(RuntimeError):
    pass


def check_release() -> dict:
    request = Request(_RELEASE, headers={"Accept": "application/vnd.github+json", "User-Agent": "Wright release check"})
    try:
        with urlopen(request, timeout=5) as response:
            release = json.loads(response.read(256_000))
    except HTTPError as exc:
        if exc.code == 404:
            return {"current": __version__, "latest": None, "available": False}
        raise ReleaseCheckError(f"GitHub returned HTTP {exc.code}") from exc
    except (URLError, OSError, ValueError) as exc:
        raise ReleaseCheckError("Could not read Wright's GitHub release") from exc
    if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
        raise ReleaseCheckError("GitHub returned invalid release metadata")
    tag = release.get("tag_name")
    link = release.get("html_url")
    if not isinstance(tag, str) or not isinstance(link, str):
        raise ReleaseCheckError("GitHub returned incomplete release metadata")
    if not link.startswith("https://github.com/lffzdd/wright/releases/tag/"):
        raise ReleaseCheckError("GitHub returned a release URL outside Wright's repository")
    try:
        available = Version(tag.lstrip("v")) > Version(__version__)
    except InvalidVersion as exc:
        raise ReleaseCheckError("Wright's latest release has an unrecognized version tag") from exc
    return {"current": __version__, "latest": tag, "available": available, "url": link}
