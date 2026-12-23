"""Which language server looks after which files, and where it is installed."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class LanguageServer:
    name: str
    # The first command that is installed is used.
    commands: tuple[tuple[str, ...], ...]
    # File ending -> the language id the protocol wants.
    languages: Mapping[str, str]
    # The nearest folder with one of these is the project the server is started for.
    markers: tuple[str, ...]
    # Without a marker the server would report every file as broken.
    needs_marker: bool = False
    options: Mapping[str, Any] = field(default_factory=dict)
    # Answers to the server's questions about its settings, by section.
    settings: Callable[[Path, Path], dict[str, Any]] = lambda _root, _scratch: {}
    # A section of ``settings`` that the server wants when it starts.
    first_section: str = ""


def _python_settings(root: Path, _scratch: Path) -> dict[str, Any]:
    python = next((path for name in (".venv", "venv") if (path := root / name / "bin" / "python").exists()), None)
    analysis = {"diagnosticMode": "openFilesOnly", "typeCheckingMode": "standard"}
    return {
        "python": {"analysis": analysis, **({"pythonPath": str(python)} if python else {})},
        "basedpyright": {"analysis": analysis},
    }


def _rust_settings(_root: Path, scratch: Path) -> dict[str, Any]:
    # The project itself is read-only for the server. A full ``cargo check`` takes too long for an edit.
    return {"rust-analyzer": {"cargo": {"targetDir": str(scratch / "target")}, "checkOnSave": False}}


_SCRIPT = {
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "typescriptreact",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascriptreact",
}

LANGUAGE_SERVERS = (
    LanguageServer(
        "python", (("basedpyright-langserver", "--stdio"), ("pyright-langserver", "--stdio")),
        {".py": "python", ".pyi": "python"},
        ("pyrightconfig.json", "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt"),
        settings=_python_settings,
    ),
    LanguageServer(
        # From version 7 the compiler is the server; the older program does not work with it.
        "typescript", (("tsc", "--lsp", "--stdio"), ("typescript-language-server", "--stdio")), _SCRIPT, ("tsconfig.json", "jsconfig.json", "package.json"),
        options={"disableAutomaticTypingAcquisition": True},
    ),
    LanguageServer("go", (("gopls",),), {".go": "go"}, ("go.work", "go.mod"), needs_marker=True),
    LanguageServer(
        "rust", (("rust-analyzer",),), {".rs": "rust"}, ("Cargo.toml",), needs_marker=True, settings=_rust_settings,
        first_section="rust-analyzer",
    ),
    LanguageServer(
        "c", (("clangd", "--background-index=false"),),
        {".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp"},
        ("compile_commands.json", "compile_flags.txt", ".clangd"), needs_marker=True,
    ),
)


def server_for(path: Path) -> LanguageServer | None:
    ending = path.suffix.lower()
    return next((server for server in LANGUAGE_SERVERS if ending in server.languages), None)


def project_of(server: LanguageServer, path: Path, workspace: Path) -> Path | None:
    """The folder to start ``server`` for: the nearest one with a marker, never outside ``workspace``."""
    for folder in path.parents:
        if not folder.is_relative_to(workspace):
            break
        if any((folder / marker).is_file() for marker in server.markers):
            return folder
    return None if server.needs_marker else workspace


def installed_command(server: LanguageServer, project: Path, workspace: Path) -> list[str] | None:
    """The server of the project itself, else the one in PATH."""
    folders = [folder for folder in (project, *project.parents) if folder.is_relative_to(workspace)]
    own = [folder / name for folder in folders for name in (".venv/bin", "venv/bin", "node_modules/.bin")]
    # A relative entry would mean another folder for the server than for Wright.
    path = [entry for entry in os.environ.get("PATH", os.defpath).split(os.pathsep) if os.path.isabs(entry)]
    search = os.pathsep.join([*map(str, own), *path])
    for program, *arguments in server.commands:
        found = shutil.which(program, path=search)
        if found and (program != "tsc" or _is_server(Path(found))):
            return [found, *arguments]
    return None


def _is_server(compiler: Path) -> bool:
    """Whether this ``tsc`` is version 7 or newer."""
    try:
        package = json.loads((compiler.resolve().parents[1] / "package.json").read_text(encoding="utf-8"))
        return package.get("name") == "typescript" and int(str(package.get("version")).split(".")[0]) >= 7
    except (OSError, ValueError, AttributeError, IndexError):
        return False
