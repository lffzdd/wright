"""User-level and per-project paths.

The workspace is the project being edited (cwd or --workspace). Runtime
state — sessions, traces, the task database, memory — lives under ~/.wright
so it does not mix with source files.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from .true_paths import resolved

# Every permission check asks for it many times, and finding a true path looks at each folder above it.
_homes: dict[str, Path] = {}


def wright_home() -> Path:
    named = os.path.expanduser(os.environ.get("WRIGHT_HOME", "").strip() or os.path.join("~", ".wright"))
    known = _homes.get(named)
    try:
        if known is not None and os.path.samestat(os.stat(named), os.stat(known)):
            return known
    except OSError:
        pass
    home = resolved(named)
    # A relative one follows the working directory, and one that does not exist yet may become a link.
    if os.path.isabs(named) and home.is_dir():
        _homes[named] = home
    return home


def chat_dir() -> Path:
    """Where a conversation without a folder works: an empty one of its own."""
    return wright_home() / "chat"


def user_instructions_path() -> Path:
    """The user's instructions for every project, like a project's AGENTS.md."""
    return wright_home() / "AGENTS.md"


_SLUG_BYTES = 164


def project_id(workspace: Path) -> str:
    root = resolved(workspace)
    digest = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:16]
    slug = "".join(
        ch if ch.isalnum() else "-" for ch in root.name
    ).strip("-") or "workspace"
    # The id names folders, and a name takes at most 255 bytes on most systems.
    slug = slug.encode("utf-8")[:_SLUG_BYTES].decode("utf-8", errors="ignore").rstrip("-")
    return f"{slug}-{digest}"


def project_state_dir(workspace: Path) -> Path:
    return wright_home() / "projects" / project_id(workspace)


def session_dir(workspace: Path) -> Path:
    return project_state_dir(workspace) / "sessions"


def run_session_dir(workspace: Path) -> Path:
    """What scheduled runs did, until someone opens one as a session."""
    return project_state_dir(workspace) / "run-sessions"


def live_session_dir(workspace: Path) -> Path:
    """Locks and addresses of the sessions that are open right now."""
    return project_state_dir(workspace) / "live"


def attachment_dir(workspace: Path) -> Path:
    """Root for session-owned binary attachments, outside edited workspaces."""
    return project_state_dir(workspace) / "attachments"


def artifact_dir(workspace: Path) -> Path:
    """Managed delivered outputs; never use the edited workspace as storage."""
    return project_state_dir(workspace) / "artifacts"


def trace_dir(workspace: Path) -> Path:
    return project_state_dir(workspace) / "traces"


def hook_transcript_path(session_id: str) -> Path:
    """The copy of an open session's conversation that its plugins' hooks read."""
    return wright_home() / "cache" / "hook-transcripts" / f"{session_id}.jsonl"


def prompt_history_path(workspace: Path) -> Path:
    """What was typed in the project's terminals, for recall and search."""
    return project_state_dir(workspace) / "prompt_history.jsonl"


def request_log_dir(workspace: Path) -> Path:
    """Each session's model requests, for the timeline's request view."""
    return project_state_dir(workspace) / "requests"


def knowledge_index_path(workspace: Path) -> Path:
    """The project's knowledge index; a cache rebuilt from its documents."""
    return project_state_dir(workspace) / "knowledge.sqlite3"


def knowledge_dir(workspace: Path | None) -> Path:
    """What the person added to search: for one project, or for all of them."""
    return (wright_home() if workspace is None else project_state_dir(workspace)) / "knowledge"


def task_db_path(workspace: Path) -> Path:
    return project_state_dir(workspace) / "tasks.sqlite3"


def user_skills_dir() -> Path:
    return wright_home() / "skills"


def project_skills_dir(workspace: Path) -> Path:
    return workspace.expanduser().resolve() / ".wright" / "skills"


def builtin_skills_dir() -> Path:
    """Skills that come with Wright, such as ``review`` and ``init``."""
    return Path(__file__).resolve().parent.parent / "resources" / "skills"


def skill_directories(workspace: Path) -> list[Path]:
    """Project skills override user skills when ids collide; both override Wright's own."""
    return [project_skills_dir(workspace), user_skills_dir(), builtin_skills_dir()]


def extension_directories() -> list[Path]:
    """Where installed skills keep their files, as far as the folders exist."""
    return [resolved(path) for path in (user_skills_dir(), builtin_skills_dir()) if path.is_dir()]


def user_works_dir() -> Path:
    return wright_home() / "works"


def builtin_works_dir(language: str) -> Path:
    """The works that come with Wright, in the language of the interface."""
    base = Path(__file__).resolve().parent.parent / "resources" / "works"
    return base / language if (base / language).is_dir() else base / "en"


def user_agents_dir() -> Path:
    return wright_home() / "agents"


def agent_directories(workspace: Path) -> list[Path]:
    """Subagent definitions; the project's override the user's of the same name."""
    return [workspace.expanduser().resolve() / ".wright" / "agents", user_agents_dir()]


def user_permission_settings_path() -> Path:
    return wright_home() / "permission_settings.json"


def project_permission_settings_path(workspace: Path) -> Path:
    return project_state_dir(workspace) / "permissions.json"


def remote_dir() -> Path:
    """The keys for reaching this computer from a phone, and the phones that may."""
    return wright_home() / "remote"


def user_preferences_path() -> Path:
    """Application preferences. Not project-scoped and not part of a session."""
    return wright_home() / "preferences.json"


def web_secret_path() -> Path:
    """What the web console signs its logins with. Commands of the agent cannot read it."""
    return wright_home() / "web_secret"


def updates_path() -> Path:
    """The last look for a newer version, and what installs the one before."""
    return wright_home() / "updates.json"


def imports_path() -> Path:
    """The conversations taken over from other coding agents."""
    return wright_home() / "imports.json"


def user_settings_path() -> Path:
    """Typed runtime settings set by the person. See docs/architecture/settings.md."""
    return wright_home() / "settings.json"


def project_settings_path(workspace: Path) -> Path:
    """Project settings; only keys marked project-safe are read from it."""
    return workspace.expanduser().resolve() / ".wright" / "settings.json"


def workspace_registry_path() -> Path:
    """Registered project directories. Selection here is not a process cwd."""
    return wright_home() / "workspaces.json"


def user_mcp_config_path() -> Path:
    return wright_home() / "mcp.json"


def project_mcp_config_path(workspace: Path) -> Path:
    return workspace.expanduser().resolve() / ".wright" / "mcp.json"


def shared_mcp_config_path(workspace: Path) -> Path:
    """The file at the top of a repository that several coding agents read."""
    return workspace.expanduser().resolve() / ".mcp.json"


def mcp_trust_path() -> Path:
    return wright_home() / "mcp_trust.json"


def hook_trust_path() -> Path:
    return wright_home() / "hook_trust.json"


def copies_dir() -> Path:
    """Copies of projects in which test questions are answered; each goes with its conversation."""
    return wright_home() / "copies"


def project_copies_dir(project_root: Path) -> Path:
    return copies_dir() / project_id(project_root)


def worktree_setup_trust_path() -> Path:
    return wright_home() / "worktree_setup_trust.json"


def worktree_setup_paths(project_root: Path) -> tuple[Path, ...]:
    """Where a project says how to get a new worktree ready: Wright's own file first, then Cursor's."""
    root = project_root.expanduser().resolve()
    return root / ".wright" / "worktrees.json", root / ".cursor" / "worktrees.json"


def project_hook_paths(workspace: Path) -> tuple[Path, ...]:
    """Where a repository keeps its hooks: Wright's own file first, then those of Claude Code."""
    root = workspace.expanduser().resolve()
    return root / ".wright" / "hooks.json", root / ".claude" / "settings.json", root / ".claude" / "settings.local.json"


def mcp_config_project(path: Path) -> Path | None:
    """The project whose ``.wright/mcp.json`` or ``.mcp.json`` this is; None for the user's own file and any other."""
    path = path.expanduser().resolve()
    if path.name == ".mcp.json":
        return path.parent
    if path.parent.name != ".wright" or path == user_mcp_config_path().resolve():
        return None
    return path.parent.parent


def mcp_config_paths(workspace: Path) -> list[Path]:
    """User config first; project `.wright/mcp.json` overrides the same server name."""
    return [user_mcp_config_path(), project_mcp_config_path(workspace)]


def directory_turns_dir() -> Path:
    """Who works in which directory right now, across every Wright process of this user."""
    return wright_home() / "run" / "turns"


def ensure_project_state(workspace: Path) -> Path:
    """Create the per-project state tree; return its root."""
    root = project_state_dir(workspace)
    session_dir(workspace).mkdir(parents=True, exist_ok=True)
    attachment_dir(workspace).mkdir(parents=True, exist_ok=True)
    artifact_dir(workspace).mkdir(parents=True, exist_ok=True)
    trace_dir(workspace).mkdir(parents=True, exist_ok=True)
    return root


def memory_dir() -> Path:
    """解析记忆目录的绝对路径。

    优先级:环境变量 WRIGHT_MEMORY_DIR > ~/.wright/memory。
    环境变量给的相对路径按【当前工作目录】解析后再 resolve。
    """
    override = os.getenv("WRIGHT_MEMORY_DIR")
    base = Path(override) if override else wright_home() / "memory"
    return base.expanduser().resolve()
