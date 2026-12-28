"""Read the official Wright release metadata from the fixed upstream repository."""

from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from packaging.version import InvalidVersion, Version

from ... import __version__
from ...common.errors import coded

_API = "https://api.github.com/repos/lffzdd/wright/releases"
_PAGES = "https://github.com/lffzdd/wright/releases"


class ReleaseCheckError(RuntimeError):
    pass


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    notes: str = ""
    # The file to install, with its checksum behind a "#"; empty for a release without one.
    wheel: str = ""

    @property
    def newer(self) -> bool:
        return Version(self.version) > Version(__version__)


def find_release(version: str = "") -> Release | None:
    """The newest release, or that of one version; ``None`` when there is none."""
    place = f"{_API}/tags/v{version}" if version else f"{_API}/latest"
    request = Request(place, headers={"Accept": "application/vnd.github+json", "User-Agent": "Wright release check"})
    try:
        with urlopen(request, timeout=5) as response:
            release = json.loads(response.read(1_000_000))
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise ReleaseCheckError(f"GitHub returned HTTP {exc.code}") from exc
    except (URLError, OSError, ValueError) as exc:
        raise coded(ReleaseCheckError("Could not read Wright's GitHub release"), "error.release_unreachable") from exc
    if not isinstance(release, dict) or release.get("draft") or (release.get("prerelease") and not version):
        raise ReleaseCheckError("GitHub returned invalid release metadata")
    tag = release.get("tag_name")
    link = release.get("html_url")
    if not isinstance(tag, str) or not isinstance(link, str):
        raise ReleaseCheckError("GitHub returned incomplete release metadata")
    if not link.startswith(f"{_PAGES}/tag/"):
        raise ReleaseCheckError("GitHub returned a release URL outside Wright's repository")
    try:
        number = str(Version(tag.removeprefix("v")))
    except InvalidVersion as exc:
        raise ReleaseCheckError("Wright's latest release has an unrecognized version tag") from exc
    return Release(number, link, str(release.get("body") or ""), _wheel(release.get("assets")))


def _wheel(assets: object) -> str:
    for asset in assets if isinstance(assets, list) else ():
        address, digest = str(asset.get("browser_download_url") or ""), str(asset.get("digest") or "")
        if address.startswith(f"{_PAGES}/download/") and address.endswith(".whl"):
            return f"{address}#{digest.replace(':', '=', 1)}" if digest.startswith("sha256:") else address
    return ""


__all__ = ["Release", "ReleaseCheckError", "find_release"]
