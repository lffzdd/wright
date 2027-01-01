"""Typed runtime settings: the schema, its defaults and per-key validation.

Settings are non-secret tunables. They come from layered sources (built-in
default, user file, project file, environment); this module only describes
each key and turns a raw value into a typed one. Merging the layers is a rule
in ``domain.policy.settings``; reading files is an infrastructure concern.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from typing import Any, Literal

from ...common.errors import coded
from .blocks import DEFAULT_LAYOUT
from .llm.image_models import IMAGE_QUALITIES
from .llm.model_names import EFFORT_LEVELS

SettingScope = Literal["user", "project"]
SettingSource = Literal["default", "user", "project", "env"]
SettingKind = Literal["str", "int", "bool", "choice", "path", "list"]

REASONING_EFFORTS = ("default", *EFFORT_LEVELS)

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})


class SettingsError(ValueError):
    """A settings file or value that cannot be used."""


@dataclass(frozen=True)
class SettingSpec:
    """One key: its type, default and where it may be set.

    ``project_safe`` keys may come from ``{project}/.wright/settings.json``. A
    project file can arrive with a cloned repository, so endpoints, paths that
    load code, and anything touching trust stay user-only. ``fail_closed``
    keys make an invalid value in a trusted layer an error instead of falling
    back, because the fallback could send data somewhere else.
    """

    key: str
    kind: SettingKind
    default: Any
    env: tuple[str, ...] = ()
    project_safe: bool = False
    fail_closed: bool = False
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    description: str = ""

    def coerce(self, raw: object) -> Any:
        """Return the typed value; raise SettingsError when it does not fit."""
        if self.kind == "list":
            return self._coerce_list(raw)
        if self.kind == "bool":
            return self._coerce_bool(raw)
        if self.kind == "int":
            return self._coerce_int(raw)
        if not isinstance(raw, str):
            raise self._wrong("must be a string", "error.setting_text")
        text = raw.strip()
        if self.kind == "choice":
            for choice in self.choices:
                if choice.lower() == text.lower():
                    return choice
            raise self._wrong(f"must be one of: {', '.join(self.choices)}", "error.setting_choice", choices=", ".join(self.choices))
        if self.kind == "path" and not text:
            raise self._wrong("must not be empty", "error.setting_empty")
        return text

    def _wrong(self, why: str, code: str, **params: object) -> SettingsError:
        return coded(SettingsError(f"{self.key} {why}"), code, key=self.key, **params)

    def _coerce_list(self, raw: object) -> tuple[str, ...]:
        if isinstance(raw, str):
            items: list[object] = list(raw.split(","))
        elif isinstance(raw, list):
            items = raw
        else:
            raise self._wrong("must be a list of strings", "error.setting_list")
        if not all(isinstance(item, str) for item in items):
            raise self._wrong("must be a list of strings", "error.setting_list")
        cleaned = (str(item).strip() for item in items)
        return tuple(dict.fromkeys(item for item in cleaned if item))

    def _coerce_bool(self, raw: object) -> bool:
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str):
            text = raw.strip().lower()
            if text in _TRUE:
                return True
            if text in _FALSE:
                return False
        raise self._wrong("must be true or false", "error.setting_bool")

    def _coerce_int(self, raw: object) -> int:
        if isinstance(raw, bool):
            raise self._wrong("must be an integer", "error.setting_integer")
        if isinstance(raw, int):
            value = raw
        elif isinstance(raw, str) and raw.strip().lstrip("-").isdigit():
            value = int(raw.strip())
        else:
            raise self._wrong("must be an integer", "error.setting_integer")
        if self.minimum is not None and value < self.minimum:
            raise self._wrong(f"must be at least {self.minimum}", "error.setting_minimum", minimum=self.minimum)
        return value

    def to_json(self, value: Any) -> Any:
        return list(value) if self.kind == "list" else value


SETTING_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec(
        "llm.model", "str", "", env=("OPENAI_MODEL",), project_safe=True,
        description="Model for new sessions; --model overrides it.",
    ),
    SettingSpec(
        "llm.models", "list", (), env=("WRIGHT_MODELS",),
        description="Models offered by the model picker; empty offers the presets and listed models of every ready provider.",
    ),
    SettingSpec(
        "llm.memory_model", "str", "", env=("OPENAI_MEMORY_MODEL",), project_safe=True,
        description="Cheaper model for memory recall, fact extraction, the memory egress check and session titles; empty uses llm.model.",
    ),
    SettingSpec(
        "llm.context_limit", "int", 0, env=("OPENAI_CONTEXT_LIMIT",),
        project_safe=True, minimum=0,
        description="How much of a model's context window a conversation may fill, in tokens, up to the window itself; 0 is automatic: the window, at most 400000.",
    ),
    SettingSpec(
        "llm.context_limits", "list", (), env=("WRIGHT_CONTEXT_LIMITS",), project_safe=True,
        description="Context windows of single models whose known window is missing or wrong, as model=tokens; used as they are, whatever llm.context_limit says.",
    ),
    SettingSpec(
        "llm.prices", "list", (), env=("WRIGHT_MODEL_PRICES",),
        description="Prices for models the built-in list lacks or prices differently, as model=input/output[/cache_read] in USD per million tokens.",
    ),
    SettingSpec(
        "llm.model_list_refresh_hours", "int", 24, env=("WRIGHT_MODEL_LIST_REFRESH_HOURS",), minimum=0,
        description="Hours before a provider's fetched model list is fetched again in the background; 0 only fetches on Refresh.",
    ),
    SettingSpec(
        "session.auto_title", "bool", True, env=("WRIGHT_AUTO_TITLE",),
        description="Name each session with one short model call after its first turn.",
    ),
    SettingSpec(
        "skills.disabled", "list", (), env=("WRIGHT_DISABLED_SKILLS",), project_safe=True,
        description="Skill ids left out of the catalog; load_skill refuses them.",
    ),
    SettingSpec(
        "memory.enabled", "bool", True, env=("WRIGHT_MEMORY_ENABLED",),
        description="Long-term memory: the resident block, recall, memory tools and turn records. The egress check stays on either way.",
    ),
    SettingSpec(
        "memory.recall", "bool", True, env=("WRIGHT_MEMORY_RECALL",),
        description="Pick relevant facts and past turns with one memory-model call per user turn; off keeps only the resident block.",
    ),
    SettingSpec(
        "memory.auto_extract", "bool", True, env=("WRIGHT_MEMORY_AUTO_EXTRACT",),
        description="Save inferred facts from finished turns without being asked; off keeps only facts written on purpose.",
    ),
    SettingSpec(
        "memory.embedding_model", "str", "", env=("WRIGHT_MEMORY_EMBEDDING_MODEL",),
        description=(
            "Also recall memories that mean the same in other words, as provider/model. Memories and each "
            "message are sent to that provider, except facts marked sensitive. Empty matches words only."
        ),
    ),
    SettingSpec(
        "logging.level", "choice", "WARNING", env=("WRIGHT_LOG_LEVEL",),
        choices=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"),
        description="Lowest level shown in the terminal; the log file always keeps INFO.",
    ),
    SettingSpec(
        "logging.request_days", "int", 14, env=("WRIGHT_REQUEST_LOG_DAYS",), minimum=0,
        description="Days to keep each model request for the timeline's request view. Zero records none.",
    ),
    SettingSpec(
        "knowledge.enabled", "bool", False, env=("WRIGHT_KNOWLEDGE_ENABLED",),
        description="Offer the knowledge_search tool.",
    ),
    SettingSpec(
        "knowledge.paths", "list", ("docs", "README.md"), env=("WRIGHT_KNOWLEDGE_PATHS",), project_safe=True,
        description="Files and folders, relative to the project, that knowledge_search indexes. "
                    "Paths outside the project are ignored.",
    ),
    # Not project_safe: either model sends document text to a provider, so a
    # cloned repository must not be able to switch it on.
    SettingSpec(
        "knowledge.embedding_model", "str", "", env=("WRIGHT_KNOWLEDGE_EMBEDDING_MODEL",),
        description="Embedding model (provider/model) for vector search alongside keywords. The documents and "
                    "each question are sent to its provider. "
                    "Empty keeps search keyword-only and local.",
    ),
    SettingSpec(
        "knowledge.rerank_model", "str", "", env=("WRIGHT_KNOWLEDGE_RERANK_MODEL",),
        description="Rerank model (provider/model) that reorders the best candidates. Each question is sent to "
                    "its provider with those passages. "
                    "Empty keeps the merged ranking.",
    ),
    SettingSpec(
        "keys.storage", "choice", "keychain", env=("WRIGHT_KEY_STORAGE",), choices=("keychain", "file"),
        description="Where API keys saved in the settings go: the system keychain, or ~/.wright/.env. "
                    "Without a keychain they go to the file either way.",
    ),
    # Not project_safe: descriptions and images go to the provider, which bills for them.
    SettingSpec(
        "images.model", "str", "", env=("WRIGHT_IMAGE_MODEL",),
        description="Image model (provider/model, cli/codex or cli/agy) for generate_image. Descriptions and images to change are sent to its "
                    "provider. Empty means the agent cannot make images.",
    ),
    SettingSpec(
        "images.quality", "choice", "auto", env=("WRIGHT_IMAGE_QUALITY",), choices=IMAGE_QUALITIES,
        description="Quality of generated images, for models that offer it. Higher is slower and costs more; "
                    "auto leaves it to the provider.",
    ),
    SettingSpec("updates.check", "bool", True, env=("WRIGHT_UPDATE_CHECK",),
                description="Look on GitHub once a day for a newer Wright and say when there is one. Nothing is installed by itself."),
    # Not project_safe: recordings go to the provider.
    SettingSpec(
        "voice.model", "str", "", env=("WRIGHT_VOICE_MODEL",),
        description="Speech recognition model (provider/model) for spoken input. Recordings are sent to its provider, "
                    "with the project and branch name as hints where it takes any. Empty turns spoken input off.",
    ),
    SettingSpec(
        "tools.web_search", "choice", "auto", env=("WRIGHT_SEARCH_PROVIDER",),
        choices=("auto", "openai", "tavily", "brave", "off"),
        description="Search provider for web_search; auto uses the first one with a key, else OpenAI's through the ChatGPT sign-in. off removes the tool.",
    ),
    SettingSpec(
        "tools.check_edits", "bool", True, env=("WRIGHT_CHECK_EDITS",),
        description="After an edit, tell the model which errors it caused. Needs a language server for the file, such as pyright.",
    ),
    # Trust and sandbox keys stay user-only. Their invalid values fall back to
    # the default, which is the strictest choice, so they need not fail closed.
    SettingSpec(
        "mcp.trust_project", "bool", False, env=("WRIGHT_TRUST_PROJECT_MCP",),
        description="Start the MCP servers that any project brings along without asking; they run commands from the repository.",
    ),
    SettingSpec(
        "hooks.trust_project", "bool", False, env=("WRIGHT_TRUST_PROJECT_HOOKS",),
        description="Run the hooks that any project brings along without asking; they run commands from the repository outside the sandbox.",
    ),
    SettingSpec(
        "sandbox.default_execution", "choice", "sandbox", env=("WRIGHT_DEFAULT_EXECUTION",),
        choices=("sandbox", "host"),
        description="Where shell commands of new sessions run; host runs them without the system sandbox.",
    ),
    SettingSpec(
        "sandbox.egress", "choice", "proxy", env=("WRIGHT_SANDBOX_EGRESS",),
        choices=("proxy", "legacy"),
        description="Sandboxed network: proxy decides each host; legacy opens or closes all of it per command. Windows always uses legacy.",
    ),
    SettingSpec(
        "sandbox.network_policy", "choice", "ask", env=("WRIGHT_SANDBOX_NETWORK_POLICY",),
        choices=("deny", "ask", "allow"), fail_closed=True,
        description="Sandbox Shell network: deny, ask under existing permission rules, or allow public proxy destinations.",
    ),
    SettingSpec(
        "sandbox.package_registries", "bool", True, env=("WRIGHT_SANDBOX_PACKAGE_REGISTRIES",),
        description="Sandboxed commands may download from well-known package registries such as PyPI and npm without asking (macOS and Linux). Off asks about them like any other host.",
    ),
    SettingSpec(
        "sandbox.local_servers", "bool", True, env=("WRIGHT_SANDBOX_LOCAL_SERVERS",),
        description="macOS: sandboxed commands may listen on localhost and reach every service on this computer. Off leaves the ports a command declares and the servers this session started.",
    ),
    SettingSpec(
        "sandbox.shared_tmp", "bool", True, env=("WRIGHT_SANDBOX_SHARED_TMP",),
        description="Commands and file tools may write to /tmp, where other programs keep files too. Off leaves each session its own temporary folder.",
    ),
    SettingSpec(
        "sandbox.cache_limit_gb", "int", 10, env=("WRIGHT_SANDBOX_CACHE_LIMIT_GB",), minimum=0,
        description="Gigabytes that the downloads kept for sandboxed commands may take, all projects together. Zero sets no limit.",
    ),
    SettingSpec("ui.send_key", "choice", "enter", env=("WRIGHT_UI_SEND_KEY",), choices=("enter", "mod"), description="Key that sends a message in Web."),
    SettingSpec("ui.restore_session", "bool", True, env=("WRIGHT_UI_RESTORE_SESSION",), description="Restore the last Web conversation and scroll position."),
    SettingSpec("ui.notifications", "bool", False, env=("WRIGHT_UI_NOTIFICATIONS",), description="Browser notifications for completion and approval."),
    SettingSpec("ui.approval_sound", "bool", False, env=("WRIGHT_UI_APPROVAL_SOUND",), description="Play a sound when an approval is requested."),
    SettingSpec("ui.terminal_notifications", "choice", "auto", env=("WRIGHT_UI_TERMINAL_NOTIFICATIONS",), choices=("auto", "bell", "off"),
                description="How a terminal session calls you when a turn ends or needs you."),
    SettingSpec("ui.accent", "choice", "indigo", env=("WRIGHT_UI_ACCENT",), choices=("indigo", "blue", "teal", "orange", "rose", "graphite"),
                description="Web accent color."),
    SettingSpec("ui.message_size", "choice", "14", env=("WRIGHT_UI_MESSAGE_SIZE",), choices=("12", "13", "14", "15", "16", "17", "18"),
                description="Web message font size in pixels."),
    SettingSpec("ui.text_font", "str", "inter", env=("WRIGHT_UI_TEXT_FONT",),
                description="Font of the messages in Web: inter, system, or the name of an installed font."),
    SettingSpec("ui.mono_font", "str", "jetbrains", env=("WRIGHT_UI_MONO_FONT",),
                description="Font of code, diffs and the terminal in Web: jetbrains, system, or the name of an installed font."),
    SettingSpec("ui.code_size", "choice", "13", env=("WRIGHT_UI_CODE_SIZE",), choices=("11", "12", "13", "14", "15", "16", "17", "18"),
                description="Size of code, diffs and the terminal in Web, in pixels."),
    SettingSpec("ui.code_wrap", "bool", False, env=("WRIGHT_UI_CODE_WRAP",), description="Wrap long lines in Web code blocks."),
    SettingSpec("ui.terminal_dock", "choice", "right", env=("WRIGHT_UI_TERMINAL_DOCK",), choices=("right", "bottom"),
                description="Location of the shell output panel."),
    SettingSpec("ui.file_editor", "choice", "auto", env=("WRIGHT_UI_FILE_EDITOR",),
                choices=("auto", "vscode", "cursor", "windsurf", "zed", "sublime"),
                description="Code editor that Web opens files in. auto: the one in $VISUAL or $EDITOR, or else the first installed."),
    SettingSpec("ui.reduce_motion", "bool", False, env=("WRIGHT_UI_REDUCE_MOTION",), description="Reduce animation in the Web console."),
    SettingSpec("session.reply_language", "choice", "auto", env=("WRIGHT_SESSION_REPLY_LANGUAGE",), choices=("auto", "en", "zh-CN"),
                description="Preferred language for Agent replies."),
    SettingSpec("session.keep_running", "bool", True, env=("WRIGHT_SESSION_KEEP_RUNNING",),
                description="Go on with unfinished work, the Web console and schedules after the terminal is closed."),
    SettingSpec("remote.enabled", "bool", False, env=("WRIGHT_REMOTE_ENABLED",), fail_closed=True,
                description="Let paired phones reach the Web console through the relay."),
    SettingSpec("remote.relay", "str", "", env=("WRIGHT_REMOTE_RELAY",), fail_closed=True,
                description="Address of the relay that phones use, such as https://wright.example.com."),
    SettingSpec("llm.monthly_budget", "int", 0, env=("WRIGHT_LLM_MONTHLY_BUDGET",), minimum=0, fail_closed=True,
                description="Global monthly model budget in USD. Zero disables the cap."),
    SettingSpec("llm.budget_alert", "bool", True, env=("WRIGHT_LLM_BUDGET_ALERT",), description="Show a reminder at 80 percent of the configured budget."),
    SettingSpec("llm.output_limit", "int", 0, env=("WRIGHT_LLM_OUTPUT_LIMIT",), minimum=0,
                description="Maximum output tokens per model request. Zero uses the provider default."),
    SettingSpec("llm.idle_timeout", "int", 300, env=("WRIGHT_LLM_IDLE_TIMEOUT",), minimum=10,
                description="Seconds a model may send nothing before the request is given up."),
    SettingSpec("llm.fast_model", "str", "", env=("WRIGHT_FAST_MODEL",), description="Model for titles and light tasks."),
    SettingSpec("llm.plan_model", "str", "", env=("WRIGHT_PLAN_MODEL",), description="Model for Plan mode."),
    SettingSpec("llm.fallback_model", "str", "", env=("WRIGHT_FALLBACK_MODEL",),
                description="Fallback when a provider returns a retriable failure before sending output."),
    SettingSpec("llm.reasoning_effort", "choice", "default", env=("WRIGHT_REASONING_EFFORT",),
                choices=REASONING_EFFORTS, description="Reasoning effort for supported models."),
    SettingSpec("llm.auto_compact", "bool", True, env=("WRIGHT_AUTO_COMPACT",), description="Fold older tool results."),
    SettingSpec("llm.compact_threshold", "choice", "75", env=("WRIGHT_COMPACT_THRESHOLD",),
                choices=("50", "55", "60", "65", "70", "75", "80", "85", "90", "95"),
                description="Context usage percent that triggers folding."),
    SettingSpec("llm.compact_strategy", "choice", "fold", env=("WRIGHT_COMPACT_STRATEGY",), choices=("fold", "summary"),
                description="fold: fold old tool results first and summarize only when that is not enough; "
                "summary: summarize at the threshold."),
    SettingSpec("llm.compact_model", "str", "", env=("WRIGHT_COMPACT_MODEL",),
                description="Model that writes conversation summaries. Empty uses the session's model."),
    SettingSpec("llm.review_model", "str", "", env=("WRIGHT_REVIEW_MODEL",),
                description="Model that reviews actions in auto mode. Empty uses the small model of the session's provider."),
    # What auto mode's reviewer goes by. Never project_safe: a repository must
    # not decide what is allowed to run.
    SettingSpec("auto_mode.environment", "list", (), env=("WRIGHT_AUTO_MODE_ENVIRONMENT",),
                description="Auto mode: places you trust with your work, such as your GitHub organization or internal hosts."),
    SettingSpec("auto_mode.allow", "list", (), env=("WRIGHT_AUTO_MODE_ALLOW",),
                description="Auto mode: actions to allow although they are blocked by default."),
    SettingSpec("auto_mode.block", "list", (), env=("WRIGHT_AUTO_MODE_BLOCK",), fail_closed=True,
                description="Auto mode: more actions to block unless you ask for them explicitly."),
    SettingSpec("auto_mode.never", "list", (), env=("WRIGHT_AUTO_MODE_NEVER",), fail_closed=True,
                description="Auto mode: actions to block even when a message asks for them."),
    SettingSpec("auto_mode.timeout", "int", 45, env=("WRIGHT_AUTO_MODE_TIMEOUT",), minimum=5,
                description="Auto mode: seconds the reviewer may take before the action is put to you, or refused when nobody can answer."),
    SettingSpec("tools.disabled", "list", (), env=("WRIGHT_DISABLED_TOOLS",), description="Disabled built-in tools."),
    SettingSpec("tools.blocks", "list", ("all",), env=("WRIGHT_BLOCKS",), project_safe=True,
                description="The blocks an agent is put together from: all, coding, minimal, bare or block ids such as plan, memory and web. "
                            "Reading, editing and commands come along unless the list has bare. "
                            "What is left out costs no context. A block with a switch of its own, such as memory.enabled, needs both."),
    SettingSpec("tools.block_sets", "list", (), env=("WRIGHT_BLOCK_SETS",),
                description="Named sets of blocks from an earlier version, each as name: block block. The console turns them into presets."),
    SettingSpec("tools.block_layout", "list", DEFAULT_LAYOUT, env=("WRIGHT_BLOCK_LAYOUT",),
                description="Where the console shows each block, as column/block or, for a group, column/name: block block. "
                            "Which are on does not depend on it."),
    SettingSpec("tools.shell_timeout", "int", 0, env=("WRIGHT_SHELL_TIMEOUT",), minimum=0,
                description="Hard Shell timeout in seconds (zero keeps current behavior)."),
    SettingSpec("tools.shell_output", "choice", "default", env=("WRIGHT_SHELL_OUTPUT",),
                choices=("default", "10000", "30000", "100000"), description="How much of a command's output the model gets at once, in bytes. It can look up the rest."),
    SettingSpec("llm.disabled_models", "list", (), env=("WRIGHT_DISABLED_MODELS",),
                description="Provider-qualified models hidden from the catalog and unavailable to new requests."),
    SettingSpec("ui.shortcuts", "list", (), env=("WRIGHT_UI_SHORTCUTS",), description="Web shortcut overrides."),
    # Losing a hooks file would also lose the hooks that deny tool calls.
    SettingSpec(
        "hooks.config", "path", "", env=("WRIGHT_HOOKS_CONFIG",), fail_closed=True,
        description="Lifecycle hooks file; --hooks-config overrides it.",
    ),
)

SPECS_BY_KEY: Mapping[str, SettingSpec] = {spec.key: spec for spec in SETTING_SPECS}


@dataclass(frozen=True)
class LlmSettings:
    model: str = ""
    models: tuple[str, ...] = ()
    memory_model: str = ""
    context_limit: int = 0
    context_limits: tuple[str, ...] = ()
    prices: tuple[str, ...] = ()
    model_list_refresh_hours: int = 24
    monthly_budget: int = 0
    budget_alert: bool = True
    output_limit: int = 0
    idle_timeout: int = 300
    fast_model: str = ""
    plan_model: str = ""
    fallback_model: str = ""
    disabled_models: tuple[str, ...] = ()
    reasoning_effort: str = "default"
    auto_compact: bool = True
    compact_threshold: str = "75"
    compact_strategy: str = "fold"
    compact_model: str = ""
    review_model: str = ""


@dataclass(frozen=True)
class SessionSettings:
    auto_title: bool = True
    reply_language: str = "auto"
    keep_running: bool = True


@dataclass(frozen=True)
class RemoteSettings:
    enabled: bool = False
    relay: str = ""


@dataclass(frozen=True)
class SkillsSettings:
    disabled: tuple[str, ...] = ()


@dataclass(frozen=True)
class MemorySettings:
    enabled: bool = True
    recall: bool = True
    auto_extract: bool = True
    embedding_model: str = ""


@dataclass(frozen=True)
class LoggingSettings:
    level: str = "WARNING"
    request_days: int = 14


@dataclass(frozen=True)
class KnowledgeSettings:
    enabled: bool = False
    paths: tuple[str, ...] = ("docs", "README.md")
    embedding_model: str = ""
    rerank_model: str = ""


@dataclass(frozen=True)
class KeysSettings:
    storage: str = "keychain"


@dataclass(frozen=True)
class ImagesSettings:
    model: str = ""
    quality: str = "auto"


@dataclass(frozen=True)
class UpdatesSettings:
    check: bool = True


@dataclass(frozen=True)
class VoiceSettings:
    model: str = ""


@dataclass(frozen=True)
class ToolsSettings:
    web_search: str = "auto"
    check_edits: bool = True
    disabled: tuple[str, ...] = ()
    blocks: tuple[str, ...] = ("all",)
    block_sets: tuple[str, ...] = ()
    block_layout: tuple[str, ...] = DEFAULT_LAYOUT
    shell_timeout: int = 0
    shell_output: str = "default"


@dataclass(frozen=True)
class McpSettings:
    trust_project: bool = False


@dataclass(frozen=True)
class SandboxSettings:
    default_execution: str = "sandbox"
    egress: str = "proxy"
    network_policy: str = "ask"
    package_registries: bool = True
    local_servers: bool = True
    shared_tmp: bool = True
    cache_limit_gb: int = 10


@dataclass(frozen=True)
class AutoModeSettings:
    environment: tuple[str, ...] = ()
    allow: tuple[str, ...] = ()
    block: tuple[str, ...] = ()
    never: tuple[str, ...] = ()
    timeout: int = 45


@dataclass(frozen=True)
class HooksSettings:
    config: str = ""
    trust_project: bool = False


@dataclass(frozen=True)
class UiSettings:
    send_key: str = "enter"
    restore_session: bool = True
    notifications: bool = False
    approval_sound: bool = False
    terminal_notifications: str = "auto"
    accent: str = "indigo"
    message_size: str = "14"
    text_font: str = "inter"
    mono_font: str = "jetbrains"
    code_size: str = "13"
    code_wrap: bool = False
    terminal_dock: str = "right"
    file_editor: str = "auto"
    reduce_motion: bool = False
    shortcuts: tuple[str, ...] = ()


_SECTIONS: Mapping[str, type] = {
    "llm": LlmSettings,
    "session": SessionSettings,
    "remote": RemoteSettings,
    "skills": SkillsSettings,
    "memory": MemorySettings,
    "logging": LoggingSettings,
    "knowledge": KnowledgeSettings,
    "keys": KeysSettings,
    "images": ImagesSettings,
    "voice": VoiceSettings,
    "updates": UpdatesSettings,
    "tools": ToolsSettings,
    "mcp": McpSettings,
    "sandbox": SandboxSettings,
    "auto_mode": AutoModeSettings,
    "hooks": HooksSettings,
    "ui": UiSettings,
}


@dataclass(frozen=True)
class WrightSettings:
    """Effective settings after merging every layer.

    ``sources`` records which layer supplied each key, for display only.
    """

    llm: LlmSettings = field(default_factory=LlmSettings)
    session: SessionSettings = field(default_factory=SessionSettings)
    remote: RemoteSettings = field(default_factory=RemoteSettings)
    skills: SkillsSettings = field(default_factory=SkillsSettings)
    memory: MemorySettings = field(default_factory=MemorySettings)
    logging: LoggingSettings = field(default_factory=LoggingSettings)
    knowledge: KnowledgeSettings = field(default_factory=KnowledgeSettings)
    keys: KeysSettings = field(default_factory=KeysSettings)
    images: ImagesSettings = field(default_factory=ImagesSettings)
    voice: VoiceSettings = field(default_factory=VoiceSettings)
    updates: UpdatesSettings = field(default_factory=UpdatesSettings)
    tools: ToolsSettings = field(default_factory=ToolsSettings)
    mcp: McpSettings = field(default_factory=McpSettings)
    sandbox: SandboxSettings = field(default_factory=SandboxSettings)
    auto_mode: AutoModeSettings = field(default_factory=AutoModeSettings)
    hooks: HooksSettings = field(default_factory=HooksSettings)
    ui: UiSettings = field(default_factory=UiSettings)
    sources: Mapping[str, SettingSource] = field(default_factory=dict, compare=False)

    @classmethod
    def from_values(
        cls,
        values: Mapping[str, Any],
        sources: Mapping[str, SettingSource] | None = None,
    ) -> WrightSettings:
        sections = {}
        for name, section_cls in _SECTIONS.items():
            sections[name] = section_cls(**{
                item.name: values[f"{name}.{item.name}"]
                for item in fields(section_cls)
                if f"{name}.{item.name}" in values
            })
        return cls(**sections, sources=dict(sources or {}))

    def value(self, key: str) -> Any:
        section, _, name = key.partition(".")
        return getattr(getattr(self, section), name)


def _check_schema() -> None:
    """The section dataclasses and the spec table must describe the same keys."""
    declared = {
        f"{name}.{item.name}": item.default
        for name, section_cls in _SECTIONS.items()
        for item in fields(section_cls)
    }
    if set(declared) != set(SPECS_BY_KEY):
        raise RuntimeError("settings sections and SETTING_SPECS disagree")
    for key, default in declared.items():
        if SPECS_BY_KEY[key].default != default:
            raise RuntimeError(f"default for {key} disagrees")


_check_schema()


__all__ = [
    "SETTING_SPECS",
    "SPECS_BY_KEY",
    "HooksSettings",
    "ImagesSettings",
    "KeysSettings",
    "KnowledgeSettings",
    "LlmSettings",
    "LoggingSettings",
    "McpSettings",
    "MemorySettings",
    "SandboxSettings",
    "SessionSettings",
    "SettingKind",
    "SettingScope",
    "SettingSource",
    "SettingSpec",
    "SettingsError",
    "SkillsSettings",
    "ToolsSettings",
    "VoiceSettings",
    "WrightSettings",
]
