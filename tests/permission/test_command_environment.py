"""The variables a sandboxed command gets from the user's environment."""

import pytest

from wright.domain.policy.permission.environment import (
    settings_for_commands,
    withheld_variables,
)

_PASSWORD = "hunter2-long"


@pytest.mark.parametrize(("name", "value"), [
    ("JAVA_HOME", "/opt/java"), ("NODE_ENV", "test"), ("CI", "1"), ("AWS_PROFILE", "work"), ("DEBUG", "app:*"),
    ("TOKENIZERS_PARALLELISM", "false"), ("MAX_TOKENS", "4096"), ("SSL_CERT_FILE", "/etc/cert.pem"),
    ("SECRET_KEY_PATH", "/keys/a"), ("GIT_AUTHOR_NAME", "A"), ("KEYBOARD_LAYOUT_NAME", "us"), ("NODE_OPTIONS", "--no-warnings"),
    ("DATABASE_URL", "postgres://postgres:postgres@localhost:5432/app"), ("API_URL", "https://api.example.com/v1"),
])
def test_ordinary_settings_reach_the_command(name, value):
    assert settings_for_commands({name: value}) == {name: value}
    assert withheld_variables({name: value}) == ()


@pytest.mark.parametrize(("name", "value"), [
    ("OPENAI_API_KEY", "x" * 12), ("GITHUB_TOKEN", "x" * 12), ("GH_PAT", "x" * 12), ("DB_PASSWORD", _PASSWORD),
    ("AWS_ACCESS_KEY_ID", "x" * 12), ("NPM_AUTH", "x" * 12), ("SENTRY_DSN", "https://x@sentry.example/1"),
    ("DATABASE_URL", f"postgres://app:{_PASSWORD}@db.example.com/app"), ("SERVICE", f"https://me:{_PASSWORD}@example.com"),
    ("HARMLESS", "ghp_" + "a1" * 18),
])
def test_secrets_are_kept_back_and_named(name, value):
    assert settings_for_commands({name: value}) == {}
    assert withheld_variables({name: value}) == (name,)


@pytest.mark.parametrize("name", [
    "HOME", "TMPDIR", "SSH_AUTH_SOCK", "BASH_ENV", "BASH_FUNC_ls%%", "LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "HTTPS_PROXY",
    "https_proxy", "GIT_DIR", "GIT_CONFIG_COUNT", "XDG_CACHE_HOME", "npm_config_cache", "CARGO_HOME", "UV_CACHE_DIR",
    "WRIGHT_HOME", "PYTHONSTARTUP", "CDPATH", "HF_HOME",
])
def test_what_would_lead_a_command_elsewhere_stays_out_without_a_word(name):
    assert settings_for_commands({name: "/somewhere"}) == {}
    assert withheld_variables({name: "/somewhere"}) == ()
