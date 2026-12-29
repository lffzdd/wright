"""Look for a newer Wright now and then, install it, and go back to the version before."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version

from ... import __version__
from ...common.errors import coded
from ...core.logger import get_logger
from ...domain.gateway.installer import Installer, InstallError
from .releases import Release, ReleaseCheckError, find_release

logger = get_logger(__name__)

_LOOK_EVERY = 20 * 60 * 60.0


class UpdateError(RuntimeError):
    """Nothing was installed."""


class Updates:
    def __init__(
        self, path: Path, installer: Installer, *, release: Callable[[str], Release | None] = find_release,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._path = path
        self._installer = installer
        self._release = release
        self._clock = clock
        self._busy = threading.Lock()

    def _noted(self) -> dict[str, Any]:
        try:
            noted = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return noted if isinstance(noted, dict) else {}

    def _note(self, **fields: Any) -> None:
        text = json.dumps({**self._noted(), **fields}, ensure_ascii=False, indent=2)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fresh = self._path.with_suffix(".new")
        fresh.write_text(text + "\n", encoding="utf-8")
        fresh.replace(self._path)

    def check(self) -> dict[str, Any]:
        """Ask GitHub now."""
        release = self._release("")
        self._note(checked_at=self._clock(), latest=release.version if release else "", url=release.url if release else "")
        return {
            "current": __version__, "latest": release.version if release else None,
            "available": bool(release and release.newer), "url": release.url if release else None,
            "notes": release.notes if release else "", "previous": self.previous(), "in_app": self._installer.in_app(),
        }

    def newer(self) -> str:
        """The newer version that the last look found. It is seldom longer ago than a day: a look starts when it is."""
        noted = self._noted()
        if self._clock() - _number(noted.get("checked_at")) > _LOOK_EVERY:
            threading.Thread(target=self._look, name="wright-release-check", daemon=True).start()
        try:
            latest = str(noted.get("latest") or "")
            return latest if latest and Version(latest) > Version(__version__) else ""
        except InvalidVersion:
            return ""

    def _look(self) -> None:
        try:
            self.check()
        except (ReleaseCheckError, OSError) as exc:
            logger.info("no look for a newer version: %s", exc)

    def previous(self) -> str:
        """The version that ``back`` installs; empty when there is none."""
        if self._installer.in_app():
            return ""
        before = self._noted().get("previous")
        return str(before.get("version") or "") if isinstance(before, dict) and before.get("requirement") else ""

    def update(self, version: str = "") -> str:
        """Install the newest release, or one version. Returns the version installed; empty when it runs already."""
        try:
            wanted = str(Version(version.removeprefix("v"))) if version else ""
        except InvalidVersion as exc:
            raise coded(UpdateError(f"{version!r} is not a version"), "error.update_version", version=version) from exc
        release = self._release(wanted)
        if release is None or not release.wheel:
            raise coded(UpdateError("there is no such release"), "error.update_no_release", version=wanted or "")
        if release.version == __version__ or (not wanted and not release.newer):
            return ""
        return self._replace(release.wheel)

    def back(self) -> str:
        before = self._noted().get("previous")
        if not self.previous():
            raise coded(UpdateError("no version before this one is known"), "error.update_no_previous")
        return self._replace(str(before["requirement"]))

    def _replace(self, requirement: str) -> str:
        if not self._busy.acquire(blocking=False):
            raise coded(UpdateError("an update is running"), "error.update_running")
        try:
            before = self._installer.requirement()
            try:
                version = self._installer.install(requirement)
            except InstallError as exc:
                if getattr(exc, "display_code", "") == "error.update_broken" and before:
                    self._installer.install(before)
                raise
            self._note(previous={"version": __version__, "requirement": before} if before else {})
            return version
        finally:
            self._busy.release()


def _number(value: object) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


__all__ = ["UpdateError", "Updates"]
