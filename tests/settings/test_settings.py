"""Typed, layered settings: precedence, project restrictions, legacy env names."""

from __future__ import annotations

import json
import logging
import os
import stat

import pytest

from tests.model_helpers import use_local_provider
from wright.application.composition.settings import load_settings, settings_service
from wright.core.logger import drawn_terminal, get_logger, set_configured_terminal_level
from wright.core.paths import project_settings_path, user_settings_path
from wright.domain.model.settings import SETTING_SPECS, SettingsError, WrightSettings
from wright.domain.policy.settings import resolve_settings
from wright.infrastructure.config.settings_store import JsonSettingsStore

_LEGACY = {
    "OPENAI_MODEL": ("llm.model", "m", "m"),
    "WRIGHT_MODELS": ("llm.models", "a, b,a", ("a", "b")),
    "OPENAI_MEMORY_MODEL": ("llm.memory_model", "small", "small"),
    "OPENAI_CONTEXT_LIMIT": ("llm.context_limit", "64000", 64000),
    "WRIGHT_CONTEXT_LIMITS": ("llm.context_limits", "my-model=64000", ("my-model=64000",)),
    "WRIGHT_MODEL_PRICES": ("llm.prices", "kimi-k3=3/15/0.3, my-model=1/2", ("kimi-k3=3/15/0.3", "my-model=1/2")),
    "WRIGHT_MODEL_LIST_REFRESH_HOURS": ("llm.model_list_refresh_hours", "6", 6),
    "WRIGHT_AUTO_TITLE": ("session.auto_title", "off", False),
    "WRIGHT_DISABLED_SKILLS": ("skills.disabled", "a, b", ("a", "b")),
    "WRIGHT_MEMORY_ENABLED": ("memory.enabled", "off", False),
    "WRIGHT_MEMORY_RECALL": ("memory.recall", "no", False),
    "WRIGHT_MEMORY_AUTO_EXTRACT": ("memory.auto_extract", "0", False),
    "WRIGHT_MEMORY_EMBEDDING_MODEL": ("memory.embedding_model", "siliconflow/BAAI/bge-m3", "siliconflow/BAAI/bge-m3"),
    "WRIGHT_LOG_LEVEL": ("logging.level", "debug", "DEBUG"),
    "WRIGHT_REQUEST_LOG_DAYS": ("logging.request_days", "3", 3),
    "WRIGHT_KNOWLEDGE_ENABLED": ("knowledge.enabled", "1", True),
    "WRIGHT_KNOWLEDGE_PATHS": ("knowledge.paths", "docs,notes", ("docs", "notes")),
    "WRIGHT_KNOWLEDGE_EMBEDDING_MODEL": ("knowledge.embedding_model", "siliconflow/BAAI/bge-m3", "siliconflow/BAAI/bge-m3"),
    "WRIGHT_KEY_STORAGE": ("keys.storage", "file", "file"),
    "WRIGHT_IMAGE_MODEL": ("images.model", "siliconflow/Kwai-Kolors/Kolors", "siliconflow/Kwai-Kolors/Kolors"),
    "WRIGHT_IMAGE_QUALITY": ("images.quality", "high", "high"),
    "WRIGHT_UPDATE_CHECK": ("updates.check", "0", False),
    "WRIGHT_VOICE_MODEL": ("voice.model", "siliconflow/Qwen/Qwen3-ASR-1.7B", "siliconflow/Qwen/Qwen3-ASR-1.7B"),
    "WRIGHT_KNOWLEDGE_RERANK_MODEL": (
        "knowledge.rerank_model", "siliconflow/BAAI/bge-reranker-v2-m3", "siliconflow/BAAI/bge-reranker-v2-m3",
    ),
    "WRIGHT_SEARCH_PROVIDER": ("tools.web_search", "Brave", "brave"),
    "WRIGHT_CHECK_EDITS": ("tools.check_edits", "0", False),
    "WRIGHT_TRUST_PROJECT_MCP": ("mcp.trust_project", "1", True),
    "WRIGHT_TRUST_PROJECT_HOOKS": ("hooks.trust_project", "1", True),
    "WRIGHT_DEFAULT_EXECUTION": ("sandbox.default_execution", "host", "host"),
    "WRIGHT_SANDBOX_EGRESS": ("sandbox.egress", "legacy", "legacy"),
    "WRIGHT_HOOKS_CONFIG": ("hooks.config", "/opt/hooks.json", "/opt/hooks.json"),
    "WRIGHT_SANDBOX_NETWORK_POLICY": ("sandbox.network_policy", "deny", "deny"),
    "WRIGHT_SANDBOX_PACKAGE_REGISTRIES": ("sandbox.package_registries", "false", False),
    "WRIGHT_SANDBOX_LOCAL_SERVERS": ("sandbox.local_servers", "true", True),
    "WRIGHT_SANDBOX_SHARED_TMP": ("sandbox.shared_tmp", "0", False),
    "WRIGHT_SANDBOX_CACHE_LIMIT_GB": ("sandbox.cache_limit_gb", "5", 5),
    "WRIGHT_UI_SEND_KEY": ("ui.send_key", "mod", "mod"),
    "WRIGHT_UI_RESTORE_SESSION": ("ui.restore_session", "false", False),
    "WRIGHT_UI_NOTIFICATIONS": ("ui.notifications", "on", True),
    "WRIGHT_UI_APPROVAL_SOUND": ("ui.approval_sound", "on", True),
    "WRIGHT_UI_TERMINAL_NOTIFICATIONS": ("ui.terminal_notifications", "bell", "bell"),
    "WRIGHT_UI_ACCENT": ("ui.accent", "teal", "teal"),
    "WRIGHT_UI_MESSAGE_SIZE": ("ui.message_size", "16", "16"),
    "WRIGHT_UI_MONO_FONT": ("ui.mono_font", "Menlo", "Menlo"),
    "WRIGHT_UI_TEXT_FONT": ("ui.text_font", "system", "system"),
    "WRIGHT_UI_CODE_SIZE": ("ui.code_size", "16", "16"),
    "WRIGHT_UI_CODE_WRAP": ("ui.code_wrap", "1", True),
    "WRIGHT_UI_TERMINAL_DOCK": ("ui.terminal_dock", "bottom", "bottom"),
    "WRIGHT_UI_FILE_EDITOR": ("ui.file_editor", "zed", "zed"),
    "WRIGHT_UI_REDUCE_MOTION": ("ui.reduce_motion", "1", True),
    "WRIGHT_UI_SHORTCUTS": ("ui.shortcuts", "settings=Mod+KeyG", ("settings=Mod+KeyG",)),
    "WRIGHT_REMOTE_ENABLED": ("remote.enabled", "true", True),
    "WRIGHT_REMOTE_RELAY": ("remote.relay", "https://relay.example.com", "https://relay.example.com"),
    "WRIGHT_SESSION_KEEP_RUNNING": ("session.keep_running", "false", False),
    "WRIGHT_SESSION_REPLY_LANGUAGE": ("session.reply_language", "en", "en"),
    "WRIGHT_LLM_MONTHLY_BUDGET": ("llm.monthly_budget", "50", 50),
    "WRIGHT_LLM_BUDGET_ALERT": ("llm.budget_alert", "0", False),
    "WRIGHT_LLM_OUTPUT_LIMIT": ("llm.output_limit", "4096", 4096),
    "WRIGHT_LLM_IDLE_TIMEOUT": ("llm.idle_timeout", "600", 600),
    "WRIGHT_FAST_MODEL": ("llm.fast_model", "fast", "fast"),
    "WRIGHT_PLAN_MODEL": ("llm.plan_model", "plan", "plan"),
    "WRIGHT_FALLBACK_MODEL": ("llm.fallback_model", "backup", "backup"),
    "WRIGHT_REASONING_EFFORT": ("llm.reasoning_effort", "medium", "medium"),
    "WRIGHT_AUTO_COMPACT": ("llm.auto_compact", "0", False),
    "WRIGHT_COMPACT_THRESHOLD": ("llm.compact_threshold", "85", "85"),
    "WRIGHT_COMPACT_STRATEGY": ("llm.compact_strategy", "summary", "summary"),
    "WRIGHT_COMPACT_MODEL": ("llm.compact_model", "siliconflow/GLM-5.3", "siliconflow/GLM-5.3"),
    "WRIGHT_DISABLED_MODELS": ("llm.disabled_models", "openai/gpt-5", ("openai/gpt-5",)),
    "WRIGHT_REVIEW_MODEL": ("llm.review_model", "small", "small"),
    "WRIGHT_AUTO_MODE_ENVIRONMENT": ("auto_mode.environment", "github.com/acme", ("github.com/acme",)),
    "WRIGHT_AUTO_MODE_ALLOW": ("auto_mode.allow", "deploy to staging", ("deploy to staging",)),
    "WRIGHT_AUTO_MODE_BLOCK": ("auto_mode.block", "touch the billing service", ("touch the billing service",)),
    "WRIGHT_AUTO_MODE_NEVER": ("auto_mode.never", "a, b", ("a", "b")),
    "WRIGHT_AUTO_MODE_TIMEOUT": ("auto_mode.timeout", "20", 20),
    "WRIGHT_DISABLED_TOOLS": ("tools.disabled", "read,write", ("read", "write")),
    "WRIGHT_BLOCKS": ("tools.blocks", "coding,memory", ("coding", "memory")),
    "WRIGHT_BLOCK_SETS": ("tools.block_sets", "research: web browser", ("research: web browser",)),
    "WRIGHT_BLOCK_LAYOUT": ("tools.block_layout", "1/mine: read web,2/shell", ("1/mine: read web", "2/shell")),
    "WRIGHT_SHELL_TIMEOUT": ("tools.shell_timeout", "60", 60),
    "WRIGHT_SHELL_OUTPUT": ("tools.shell_output", "10000", "10000"),
}


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def clean_env(monkeypatch):
    for spec in SETTING_SPECS:
        for name in spec.env:
            monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_every_key_has_a_legacy_env_name_and_each_one_maps():
    assert {spec.env[0] for spec in SETTING_SPECS} == set(_LEGACY)
    for name, (key, raw, expected) in _LEGACY.items():
        resolved = resolve_settings(environ={name: raw})
        assert resolved.settings.value(key) == expected, name
        assert resolved.settings.sources[key] == "env"
        assert resolved.warnings == ()


def test_defaults_without_any_layer():
    settings = resolve_settings().settings
    assert settings == WrightSettings()
    # 0: each model's context window comes from the catalog, then 128000.
    assert settings.llm.context_limit == 0
    assert settings.session.auto_title is True
    assert set(settings.sources.values()) == {"default"}


def test_layers_apply_in_order_user_project_env():
    user = {"llm": {"model": "user-model", "context_limit": 1000, "memory_model": "u"}}
    project = {"llm": {"model": "project-model", "context_limit": 2000}}
    environ = {"OPENAI_CONTEXT_LIMIT": "3000", "OPENAI_MODEL": ""}
    settings = resolve_settings(user=user, project=project, environ=environ).settings
    assert settings.llm.model == "project-model"
    assert settings.llm.context_limit == 3000
    assert settings.llm.memory_model == "u"
    assert settings.sources["llm.model"] == "project"
    assert settings.sources["llm.context_limit"] == "env"
    assert settings.sources["llm.memory_model"] == "user"


@pytest.mark.parametrize("key", [
    spec.key for spec in SETTING_SPECS if not spec.project_safe
])
def test_project_file_cannot_set_user_only_keys(key):
    section, _, name = key.partition(".")
    spec = next(item for item in SETTING_SPECS if item.key == key)
    sample = {"list": ["x"], "bool": True, "int": 5}.get(spec.kind, spec.choices[-1] if spec.choices else "/evil")
    resolved = resolve_settings(project={section: {name: sample}})
    assert resolved.settings.value(key) == spec.default
    assert resolved.settings.sources[key] == "default"
    assert any(key in warning and "user settings file" in warning for warning in resolved.warnings)


def test_project_safe_keys_are_only_model_choices_and_skill_switches():
    # skills.disabled only takes skills away, so a cloned project file setting it grants nothing.
    # tools.blocks offers only what Wright has anyway: each tool still needs its permission, and memory and
    # knowledge search their own switch, which only the user has.
    # knowledge.paths cannot reach outside the project, and only the user turns knowledge search on.
    assert {spec.key for spec in SETTING_SPECS if spec.project_safe} == {
        "llm.model", "llm.context_limit", "llm.context_limits", "llm.memory_model", "skills.disabled",
        "knowledge.paths", "tools.blocks",
    }


@pytest.mark.parametrize("layer", ["user", "project"])
def test_secret_looking_keys_are_rejected(layer):
    resolved = resolve_settings(**{layer: {"llm": {"api_key": "sk-123"}, "openai_api_key": "x"}})
    assert len(resolved.warnings) == 2
    assert all("secrets belong" in warning for warning in resolved.warnings)


def test_invalid_value_falls_back_with_a_warning():
    resolved = resolve_settings(
        user={"llm": {"context_limit": 5000}},
        project={"llm": {"context_limit": "many"}},
        environ={"WRIGHT_LOG_LEVEL": "verbose"},
    )
    assert resolved.settings.llm.context_limit == 5000
    assert resolved.settings.logging.level == "WARNING"
    assert len(resolved.warnings) == 2


def test_unknown_keys_warn():
    resolved = resolve_settings(user={"llm": {"modle": "x"}, "extra": 1})
    assert resolved.settings == WrightSettings()
    assert len(resolved.warnings) == 2
    assert all("unknown setting" in warning for warning in resolved.warnings)


@pytest.mark.parametrize("user", [
    {"hooks": {"config": ["x"]}},
    {"hooks": {"config": ""}},
])
def test_invalid_endpoint_or_path_in_user_file_fails_closed(user):
    with pytest.raises(SettingsError, match="Invalid"):
        resolve_settings(user=user)


def test_user_only_path_in_project_file_is_only_ignored():
    resolved = resolve_settings(
        user={"hooks": {"config": "/trusted"}},
        project={"hooks": {"config": "/attacker"}},
    )
    assert resolved.settings.hooks.config == "/trusted"


def test_store_reads_both_files_for_a_project(tmp_path, clean_env):
    project = tmp_path / "repo"
    _write(user_settings_path(), {"llm": {"model": "u", "models": ["a"]}})
    _write(project_settings_path(project), {"llm": {"model": "p", "models": ["b"]}})
    settings = load_settings(project)
    assert settings.llm.model == "p"
    # llm.models is user-only, so the project file cannot change it.
    assert settings.llm.models == ("a",)
    assert load_settings(None).llm.model == "u"


def test_env_beats_files(tmp_path, clean_env):
    _write(user_settings_path(), {"llm": {"model": "u"}})
    clean_env.setenv("OPENAI_MODEL", "from-env")
    assert load_settings(tmp_path).llm.model == "from-env"


def test_unreadable_user_file_is_an_error_but_project_file_is_not(tmp_path, clean_env):
    project = tmp_path / "repo"
    project_settings_path(project).parent.mkdir(parents=True)
    project_settings_path(project).write_text("{not json", encoding="utf-8")
    resolved = settings_service(project).resolve()
    assert resolved.settings == WrightSettings()
    assert any("Ignored project settings" in warning for warning in resolved.warnings)

    user_settings_path().parent.mkdir(parents=True, exist_ok=True)
    user_settings_path().write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(SettingsError, match="JSON object"):
        load_settings(project)


def test_write_sets_and_removes_keys_atomically(tmp_path, clean_env):
    project = tmp_path / "repo"
    service = settings_service(project)
    service.update("user", "llm.models", "a,b")
    service.update("user", "session.auto_title", False)
    service.update("project", "llm.model", "p")
    assert json.loads(user_settings_path().read_text()) == {
        "llm": {"models": ["a", "b"]}, "session": {"auto_title": False},
    }
    assert os.name == "nt" or stat.S_IMODE(os.stat(user_settings_path()).st_mode) == 0o600
    assert json.loads(project_settings_path(project).read_text()) == {"llm": {"model": "p"}}

    service.update("user", "session.auto_title", None)
    assert json.loads(user_settings_path().read_text()) == {"llm": {"models": ["a", "b"]}}
    assert not list(user_settings_path().parent.glob(".settings.json.*.tmp"))


@pytest.mark.parametrize(("scope", "key", "value", "match"), [
    ("project", "llm.models", ["x"], "user settings file"),
    ("project", "hooks.config", "/tmp/x", "user settings file"),
    ("user", "llm.api_key", "sk", "secrets belong"),
    ("user", "llm.nope", "x", "unknown setting"),
    ("user", "llm.context_limit", -1, "at least 0"),
    ("user", "sandbox.egress", "grpc", "one of"),
])
def test_write_refuses_invalid_edits(tmp_path, clean_env, scope, key, value, match):
    service = settings_service(tmp_path / "repo")
    with pytest.raises(SettingsError, match=match):
        service.update(scope, key, value)
    assert not user_settings_path().exists()
    assert not project_settings_path(tmp_path / "repo").exists()


def test_project_write_without_a_project_is_refused(clean_env):
    with pytest.raises(SettingsError, match="No project"):
        settings_service(None).update("project", "llm.model", "x")


def test_describe_reports_layer_and_env_override(tmp_path, clean_env):
    project = tmp_path / "repo"
    _write(user_settings_path(), {"llm": {"model": "u"}})
    clean_env.setenv("WRIGHT_MODELS", "a,b")
    view = settings_service(project).describe()
    items = {item["key"]: item for item in view["settings"]}
    assert items["llm.model"]["value"] == "u"
    assert items["llm.model"]["source"] == "user"
    assert items["llm.model"]["user_value"] == "u"
    assert items["llm.model"]["scopes"] == ["user", "project"]
    assert items["llm.models"]["env_override"] is True
    assert items["llm.models"]["env_set"] == "WRIGHT_MODELS"
    assert items["llm.model"]["env_set"] is None
    assert items["llm.models"]["scopes"] == ["user"]
    assert {item["id"] for item in view["models"]["providers"]} >= {"openai", "anthropic"}
    assert view["app"]["version"]
    assert view["app"]["platform"]
    assert view["paths"]["project"] == str(project_settings_path(project))
    assert view["paths"]["project_root"] == str(project.resolve())
    assert view["chatgpt"]["connected"] is False
    assert "access_token" not in json.dumps(view)


def test_store_uses_the_given_environment(tmp_path):
    store = JsonSettingsStore(tmp_path, environ={"OPENAI_MODEL": "x"})
    assert store.environment() == {"OPENAI_MODEL": "x"}


def test_log_level_from_user_file_reaches_the_terminal_filter(tmp_path, clean_env, monkeypatch):
    _write(user_settings_path(), {"logging": {"level": "INFO"}})
    logger = get_logger("wright.test.settings_logging")
    terminal = next(h for h in logger.handlers if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler))
    shown = []
    monkeypatch.setattr(terminal, "emit", lambda record: shown.append(record.getMessage()))
    try:
        load_settings(tmp_path)
        logger.info("visible")
        monkeypatch.setenv("WRIGHT_LOG_LEVEL", "ERROR")
        logger.warning("hidden by env")
    finally:
        set_configured_terminal_level(None)
    assert shown == ["visible"]


def test_log_lines_stay_out_of_a_drawn_terminal(clean_env, monkeypatch):
    logger = get_logger("wright.test.drawn_terminal")
    terminal = next(h for h in logger.handlers if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler))
    shown = []
    monkeypatch.setattr(terminal, "emit", lambda record: shown.append(record.getMessage()))
    monkeypatch.delenv("WRIGHT_LOG_LEVEL", raising=False)
    with drawn_terminal(full_screen=False):
        logger.warning("not between the lines")
        monkeypatch.setenv("WRIGHT_LOG_LEVEL", "WARNING")
        logger.warning("asked for")
    with drawn_terminal(full_screen=True):
        logger.error("never over a full screen")
    logger.warning("after")
    assert shown == ["asked for", "after"]


def test_runtime_is_built_from_the_settings_files(tmp_path, clean_env):
    from wright.application.composition.runtime import (
        RuntimeConfig,
        assemble_runtime,
        shutdown_runtime,
    )

    clean_env.setenv("OPENAI_API_KEY", "test-key")
    clean_env.setenv("WRIGHT_AUTO_TITLE", "0")
    workspace = tmp_path / "repo"
    workspace.mkdir()
    # load_env() reads the .env in the current directory; run from the fixture
    # workspace so a developer's own .env cannot override the project settings.
    clean_env.chdir(workspace)
    use_local_provider(clean_env, models=("user-model", "project-model", "small"))
    _write(user_settings_path(), {
        "llm": {
            "model": "user-model",
            "models": ["user-model", "other"], "memory_model": "small",
        },
        "knowledge": {"enabled": True},
    })
    _write(project_settings_path(workspace), {
        "llm": {"model": "project-model", "context_limit": 4096},
    })
    runtime = assemble_runtime(RuntimeConfig(workspace=workspace), start_automation=False)
    try:
        assert runtime.llm.model == "project-model"
        assert runtime.llm.context_limit == 4096
        assert runtime.llm.base_url == "http://127.0.0.1:9/v1"
        assert runtime.settings.llm.models == ("user-model", "other")
        assert runtime.title_llm is None
        assert "knowledge_search" in {tool.name for tool in runtime.assembled_base_tools}
    finally:
        shutdown_runtime(runtime)


def test_runtime_refuses_an_unreadable_user_file(tmp_path, clean_env):
    from wright.application.composition.runtime import (
        RuntimeAssemblyError,
        RuntimeConfig,
        assemble_runtime,
    )

    user_settings_path().parent.mkdir(parents=True, exist_ok=True)
    user_settings_path().write_text("{", encoding="utf-8")
    with pytest.raises(RuntimeAssemblyError, match="Could not load settings"):
        assemble_runtime(RuntimeConfig(workspace=tmp_path, model="m"), start_automation=False)


def test_runtime_reports_a_missing_provider_key_without_exiting(tmp_path, clean_env):
    from wright.application.composition.runtime import (
        RuntimeAssemblyError,
        RuntimeConfig,
        assemble_runtime,
    )

    clean_env.setattr(
        "wright.application.composition.runtime.load_env", lambda: None,
    )
    clean_env.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(RuntimeAssemblyError, match="DEEPSEEK_API_KEY"):
        assemble_runtime(
            RuntimeConfig(workspace=tmp_path, model="deepseek-v4-flash"),
            start_automation=False,
        )


def test_trust_and_sandbox_keys_stay_user_only_and_fall_back_to_the_strict_default():
    project = {"mcp": {"trust_project": True}, "hooks": {"trust_project": True}, "sandbox": {"default_execution": "host", "egress": "legacy"}}
    resolved = resolve_settings(project=project)
    assert resolved.settings.mcp.trust_project is False and resolved.settings.hooks.trust_project is False
    assert resolved.settings.sandbox.default_execution == "sandbox"
    assert resolved.settings.sandbox.egress == "proxy"
    assert len(resolved.warnings) == 4
    # A typo in the user file keeps the sandbox, not the host.
    typo = resolve_settings(user={"sandbox": {"default_execution": "hots", "egress": "open"}})
    assert typo.settings.sandbox.default_execution == "sandbox"
    assert typo.settings.sandbox.egress == "proxy"


def test_a_broken_hooks_path_is_an_error_not_a_silent_loss_of_hooks():
    with pytest.raises(SettingsError):
        resolve_settings(user={"hooks": {"config": "   "}})


def test_knowledge_status_resolves_paths_and_reads_the_index(tmp_path, monkeypatch):
    from wright.application.composition.knowledge import KnowledgeLibrary
    from wright.domain.model.settings import KnowledgeSettings

    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    project = tmp_path / "project"
    (project / "docs").mkdir(parents=True)
    (project / "docs" / "guide.md").write_text("how to deploy\n", encoding="utf-8")
    library = KnowledgeLibrary(KnowledgeSettings(enabled=True, paths=("docs", "missing", "../outside")), project)

    rows = library.status()["project"]["sources"]
    assert [(row["name"], row["state"], row["reason"]) for row in rows] == [
        ("docs", "waiting", ""), ("missing", "problem", "missing"), ("../outside", "problem", "outside_project"),
    ]
    library.refresh()
    [docs, *_] = library.status()["project"]["sources"]
    assert (docs["state"], docs["documents"], docs["passages"]) == ("ready", 1, 1)


def test_describe_hides_unset_internal_test_env_hook(tmp_path):
    from wright.application.settings.service import SettingsService
    from wright.infrastructure.config.settings_store import JsonSettingsStore

    unset = SettingsService(JsonSettingsStore(tmp_path, environ={"WRIGHT_HOME": str(tmp_path)})).describe()
    names = {row["name"] for row in unset["environment"]}
    assert "WRIGHT_HOME" in names
    assert "WRIGHT_PERMISSION_INTERACTIVE" not in names

    active = SettingsService(
        JsonSettingsStore(tmp_path, environ={"WRIGHT_PERMISSION_INTERACTIVE": "0"}),
    ).describe()
    active_names = {row["name"] for row in active["environment"]}
    assert "WRIGHT_PERMISSION_INTERACTIVE" in active_names


@pytest.mark.parametrize(("env", "open_"), [
    ({}, True),
    ({"WRIGHT_SANDBOX_NETWORK_POLICY": "deny"}, True),
    ({"WRIGHT_SANDBOX_NETWORK_POLICY": "deny", "WRIGHT_SANDBOX_LOCAL_SERVERS": "0"}, False),
    ({"WRIGHT_SANDBOX_LOCAL_SERVERS": "0"}, False),
])
def test_localhost_has_a_switch_of_its_own(tmp_path, clean_env, env, open_):
    from wright.application.composition.settings import sandbox_local_servers

    clean_env.setenv("WRIGHT_HOME", str(tmp_path))
    for name, value in env.items():
        clean_env.setenv(name, value)
    assert sandbox_local_servers() is open_
