"""Which language server looks after which files, and where it is installed."""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ...core.true_paths import resolved
from ...domain.model.plugin import PluginLanguageServer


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
    # What a plugin adds: settings over the ones above, environment, folders to see, the folder to start in.
    more_settings: Mapping[str, Any] = field(default_factory=dict)
    env: Mapping[str, str] = field(default_factory=dict)
    readable: tuple[Path, ...] = ()
    folder: str = ""
    start_seconds: float = 60.0

    def language_of(self, path: Path) -> str | None:
        # ``.C`` can mean another language than ``.c``.
        return self.languages.get(path.suffix) or self.languages.get(path.suffix.lower())

    def all_settings(self, project: Path, scratch: Path) -> dict[str, Any]:
        return _merged(self.settings(project, scratch), self.more_settings)


def _merged(under: Mapping[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    both = {key: _merged(under[key], over[key]) for key in under.keys() & over.keys()
            if isinstance(under[key], Mapping) and isinstance(over[key], Mapping)}
    return {**under, **over, **both}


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
        {".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp", ".hxx": "cpp"},
        ("compile_commands.json", "compile_flags.txt", ".clangd"), needs_marker=True,
    ),
)


def cannot_run(command: str) -> str:
    """Why a program that is installed is of no use here; empty when it is."""
    if sys.platform == "darwin" and Path(command).name == "sourcekit-lsp":
        # It ends at the first file. What it asks for would run the project's macros outside the sandbox.
        return "it needs a service of macOS that the sandbox does not allow"
    return ""


def server_of_plugin(plugin: str, server: PluginLanguageServer) -> LanguageServer:
    """What a plugin says, over what Wright knows about the same program.

    A plugin for Pyright names little more than the program. Wright also knows
    how to show it the project's packages and what to leave out in the sandbox.
    """
    own = next((item for item in LANGUAGE_SERVERS if server.command in {command[0] for command in item.commands}), None)
    if own is None:
        own = LanguageServer(server.name, ((server.command, *server.args),), {}, ())
    return replace(
        own, name=f"{plugin}:{server.name}", languages={**own.languages, **server.languages},
        options=_merged(own.options, server.options), more_settings=server.settings, env=server.env,
        readable=server.readable, folder=server.folder, start_seconds=server.start_seconds or own.start_seconds,
    )


def servers_for(path: Path, of_plugins: Iterable[LanguageServer] = ()) -> list[LanguageServer]:
    """Who can look after a file, best first: somebody installed the plugin for a reason."""
    return [server for server in (*of_plugins, *LANGUAGE_SERVERS) if server.language_of(path)]


def project_of(server: LanguageServer, path: Path, workspace: Path) -> Path | None:
    """The folder to start ``server`` for: the nearest one with a marker, never outside ``workspace``."""
    if server.folder:
        folder = resolved(workspace / server.folder.replace("${CLAUDE_PROJECT_DIR}", str(workspace)))
        return folder if folder.is_relative_to(workspace) and folder.is_dir() else None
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
        arguments = [argument.replace("${CLAUDE_PROJECT_DIR}", str(workspace)) for argument in arguments]
        found = shutil.which(program, path=search)
        if found and _is_there(Path(found)) and (program != "tsc" or _is_server(Path(found))):
            return [found, *arguments]
    return None


def _is_there(program: Path) -> bool:
    """False for what rustup puts in PATH for a part that was never added."""
    if resolved(program).name != "rustup":
        return True
    home = Path(os.environ.get("RUSTUP_HOME") or Path.home() / ".rustup")
    return any(home.glob(f"toolchains/*/bin/{program.name}"))


def _is_server(compiler: Path) -> bool:
    """Whether this ``tsc`` is version 7 or newer."""
    try:
        package = json.loads((compiler.resolve().parents[1] / "package.json").read_text(encoding="utf-8"))
        return package.get("name") == "typescript" and int(str(package.get("version")).split(".")[0]) >= 7
    except (OSError, ValueError, AttributeError, IndexError):
        return False
