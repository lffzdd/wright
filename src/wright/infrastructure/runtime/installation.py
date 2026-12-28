"""Replace the running copy of Wright with the tool that installed it: uv, pipx or pip."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from importlib.metadata import Distribution, PackageNotFoundError, distribution
from pathlib import Path

from ...common.errors import coded
from ...core.compat import tomllib
from ...domain.gateway.installer import InstallError

_INSTALL_SECONDS = 900
_VERSION = re.compile(r"\d+(?:\.\w+)+")


def _distribution() -> Distribution | None:
    try:
        return distribution("wright")
    except PackageNotFoundError:
        return None


class Installation:
    def __init__(
        self, prefix: Path | None = None, *, find: Callable[[], Distribution | None] = _distribution,
        platform: str = sys.platform,
    ) -> None:
        self._prefix = prefix or Path(sys.prefix)
        self._find = find
        self._platform = platform

    def in_app(self) -> bool:
        return (self._prefix.parent / "runtime.json").is_file()  # written by desktop/scripts/runtime.mjs

    def _origin(self) -> dict:
        """What the installing tool noted about where this copy came from (``direct_url.json``)."""
        found = self._find()
        try:
            noted = json.loads((found.read_text("direct_url.json") if found else None) or "{}")
        except ValueError:
            return {}
        return noted if isinstance(noted, dict) else {}

    def _receipt(self) -> dict:
        try:
            return tomllib.loads((self._prefix / "uv-receipt.toml").read_text(encoding="utf-8")).get("tool", {})
        except (OSError, ValueError):
            return {}

    def _extras(self) -> str:
        for item in self._receipt().get("requirements", ()):
            if item.get("name") == "wright" and item.get("extras"):
                return f"[{','.join(item['extras'])}]"
        return ""

    def requirement(self) -> str:
        if self.in_app():
            return ""
        origin = self._origin()
        url = str(origin.get("url") or "")
        if not url or (origin.get("dir_info") or {}).get("editable"):
            return ""
        if commit := (origin.get("vcs_info") or {}).get("commit_id"):
            return f"git+{url}@{commit}"
        if url.startswith("file:") and "dir_info" in origin:
            return ""  # that folder holds something else by now
        digest = str(((origin.get("archive_info") or {}).get("hashes") or {}).get("sha256") or "")
        return f"{url}#sha256={digest}" if digest else url

    def command(self, requirement: str) -> list[str]:
        if self.in_app():
            raise coded(InstallError("this Wright is a part of the desktop app; update it in the app"), "error.update_app")
        origin = self._origin()
        if self._find() is None or (origin.get("dir_info") or {}).get("editable"):
            raise coded(InstallError("this Wright runs from its source folder; update it there with git pull"), "error.update_source")
        named = f"wright{self._extras()} @ {requirement}"
        if (self._prefix / "uv-receipt.toml").is_file():
            return [self._tool("uv"), "tool", "install", "--force", named]
        if (self._prefix / "pipx_metadata.json").is_file():
            return [self._tool("pipx"), "install", "--force", named]
        if self._prefix != Path(sys.base_prefix) and (self._prefix / "pyvenv.cfg").is_file():
            uv = shutil.which("uv")
            if uv:
                return [uv, "pip", "install", "--python", str(self._program("python")), named]
            return [str(self._program("python")), "-m", "pip", "install", named]
        raise coded(InstallError("it is not known how this Wright was installed"), "error.update_unknown")

    def _tool(self, name: str) -> str:
        """Programs started at login or by the desktop do not see the folder both tools live in."""
        usual = Path.home() / ".local" / "bin" / name
        found = shutil.which(name) or (str(usual) if usual.is_file() else "")
        if not found:
            raise coded(InstallError(f"{name} installed this Wright, and it is not found any more"), "error.update_tool", tool=name)
        return found

    def _program(self, name: str) -> Path:
        return self._prefix / ("Scripts" if self._platform == "win32" else "bin") / name

    def _surroundings(self) -> dict[str, str]:
        """uv is told the places it used, which the person may have set only in a shell."""
        environment = dict(os.environ)
        if (self._prefix / "uv-receipt.toml").is_file():
            environment["UV_TOOL_DIR"] = str(self._prefix.parent)
            for item in self._receipt().get("entrypoints", ()):
                if item.get("name") == "wright" and item.get("install-path"):
                    environment["UV_TOOL_BIN_DIR"] = str(Path(item["install-path"]).parent)
        return environment

    def install(self, requirement: str) -> str:
        command = self.command(requirement)
        if self._platform == "win32":
            # Windows does not let go of a program that runs, and this one does.
            text = subprocess.list2cmdline(command)
            raise coded(InstallError(f"close Wright and run: {text}"), "error.update_windows", command=text)
        try:
            done = subprocess.run(
                command, env=self._surroundings(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                timeout=_INSTALL_SECONDS, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise self._failed(command, str(exc)) from exc
        if done.returncode:
            raise self._failed(command, "\n".join((done.stderr or done.stdout).strip().splitlines()[-6:]))
        return self._reported()

    @staticmethod
    def _failed(command: list[str], detail: str) -> InstallError:
        return coded(
            InstallError(f"{shlex.join(command)} failed: {detail}"), "error.update_failed",
            command=shlex.join(command), detail=detail,
        )

    def _reported(self) -> str:
        """The version the new copy tells: that it starts at all is the point."""
        try:
            done = subprocess.run(
                [str(self._program("wright")), "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                timeout=120, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise coded(InstallError(f"the new version does not start: {exc}"), "error.update_broken", detail=str(exc)) from exc
        found = _VERSION.search(done.stdout)
        if done.returncode or found is None:
            detail = "\n".join((done.stderr or done.stdout).strip().splitlines()[-4:])
            raise coded(InstallError(f"the new version does not start: {detail}"), "error.update_broken", detail=detail)
        return found.group(0)


__all__ = ["Installation"]
