"""The system prompt, rendered from the tools and memory an agent has now.

A session stores the prompt it started with, but every request renders a
fresh one: a resumed session may have other tools, or memory turned off, and
the model must not be told about tools it no longer has. The rendering is
deterministic, so the provider's prompt cache still matches between requests.
"""

from __future__ import annotations

import platform
import shutil
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from ...domain.model.tool_names import CALL_TOOL, SHELL
from ...domain.prompt import build_system_prompt
from ..tool_execution.tool_search import DISCOVERY_TOOL_NAMES
from ..workspace.git_status import current_branch
from .components import PreparedTools

if TYPE_CHECKING:
    from ..memory import MemoryManager


def render_system_prompt(
    prepared: PreparedTools,
    memory: MemoryManager | None,
    role_instruction: str = "",
    project_instructions: str = "",
    *,
    environment: str = "",
    skill_catalog: str = "",
    lookup: bool = False,
) -> str:
    """Static instructions for these tools; the resident memory block is added per request."""
    prompt_tools = [
        tool for tool in prepared.tools
        if tool.name not in DISCOVERY_TOOL_NAMES and tool.list_in_system_prompt
    ]
    return build_system_prompt(
        prompt_tools,
        memory_section=memory.instructions() if memory else "",
        role_instruction=role_instruction or getattr(prepared.profile, "role_instruction", ""),
        project_instructions=project_instructions if prepared.project else "",
        agent_instructions=prepared.profile.agent_instructions,
        work=(prepared.profile.work_name, prepared.profile.work_instructions),
        call_tool=any(tool.name == CALL_TOOL for tool in prepared.tools),
        environment=_environment_for(environment, {tool.name for tool in prompt_tools}),
        skill_catalog=skill_catalog,
        lookup=lookup,
        habits=prepared.habits,
    )


# What a project is built and tested with. Which of these exist decides the first command, and a wrong guess costs a reply.
_PROGRAMS = (
    "python", "python3", "uv", "node", "npm", "pnpm", "yarn", "bun", "deno", "go", "cargo", "java", "mvn", "gradle",
    "ruby", "php", "dotnet", "swift", "cmake", "make", "docker", "gh",
)


_INSTALLED, _BRANCH, _NO_BRANCH = "- Installed: ", "- Git branch: ", "- Not a git checkout"


def _environment_for(environment: str, names: set[str]) -> str:
    """Without commands it does not matter what is installed, nor which branch is checked out."""
    if SHELL in names:
        return environment
    return "\n".join(line for line in environment.splitlines() if not line.startswith((_INSTALLED, _BRANCH, _NO_BRANCH)))


def _programs() -> str:
    found = [name for name in _PROGRAMS if shutil.which(name)]
    if "python3" in found and "python" not in found:
        found[found.index("python3")] = "python3 (there is no python)"
    if shutil.which("corepack"):  # comes with Node and runs these without installing them
        found += [f"{name} (as corepack {name})" for name in ("pnpm", "yarn") if name not in found]
    return ", ".join(found)


def describe_environment(
    workspace: Path, *, temporary: Path | None = None, folders: Iterable[tuple[Path, bool]] = (), today: date | None = None,
) -> str:
    """Where and when the session runs, as it was when the session started.

    Captured once so the prompt prefix stays the same for the whole session;
    the model can ask the shell when it needs the current state.
    """
    if platform.system() == "Darwin":
        system = f"macOS {platform.mac_ver()[0]}".strip()
    else:
        system = f"{platform.system() or 'unknown'} {platform.release()}".strip()
    branch = current_branch(workspace)
    programs = _programs()
    lines = [
        "# Environment",
        "",
        "As of when this session started:",
        f"- Working directory: {workspace}",
        *([f"- Temporary folder: {temporary} (kept for this session; write there without asking, instead of in the project)"]
          if temporary is not None else []),
        *(f"- Also open to you: {folder} ({'read and write' if writable else 'read only'}; belongs to the task, but is not the project)"
          for folder, writable in folders),
        f"- Platform: {system}",
        *([f"{_INSTALLED}{programs}"] if programs else []),
        f"- Date: {today or date.today():%Y-%m-%d, %A}",
        f"{_BRANCH}{branch}" if branch else _NO_BRANCH,
    ]
    return "\n".join(lines)


__all__ = ["describe_environment", "render_system_prompt"]
