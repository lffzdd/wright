"""Where sign-ins and private keys are kept, as places a sandboxed command may not read.

Sandboxed commands on macOS and Linux may read the computer's files, as the
tools they run expect. These places are the exception until the user authorizes
one by name: a grant for a folder above it, the home folder for example, says
nothing about the sign-ins inside. The module only names places; the sandbox
resolves and enforces them.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
from pathlib import Path

# Windows gives a command only the folders it was granted, so nothing is open there.
SHELL_READS_OPENLY = sys.platform != "win32"

# Relative to the home folder. A folder covers everything below it.
_IN_HOME = (
    # Keys and password stores
    ".ssh", ".gnupg", ".password-store", ".local/share/keyrings", ".local/share/kwalletd", ".vault-token",
    ".config/op", ".op", ".config/age", ".config/sops", "Library/Application Support/sops", "Library/Keychains",
    # Clouds and clusters
    ".aws", ".azure", ".config/gcloud", ".boto", ".s3cfg", ".oci", ".aliyun", ".tccli", ".bluemix", ".kube", ".config/doctl",
    "Library/Application Support/doctl", ".config/rclone", ".docker/config.json", ".config/containers/auth.json",
    ".terraform.d/credentials.tfrc.json", ".terraformrc", ".pulumi/credentials.json", ".fly", ".railway",
    ".wrangler", ".config/.wrangler", "Library/Preferences/.wrangler", ".netlify", ".config/netlify",
    "Library/Preferences/netlify", ".local/share/com.vercel.cli", "Library/Application Support/com.vercel.cli",
    ".config/configstore", ".config/stripe", ".supabase",
    # Git hosts
    ".git-credentials", ".config/git/credentials", ".config/gh", ".config/hub", ".config/glab-cli",
    "Library/Application Support/glab-cli", ".netrc", "_netrc",
    # Package registries
    ".npmrc", ".yarnrc", ".yarnrc.yml", ".bunfig.toml", ".config/pnpm/rc", ".config/pnpm/auth.ini",
    "Library/Preferences/pnpm/rc", "Library/Preferences/pnpm/auth.ini", ".pypirc", ".pip/pip.conf",
    ".config/pip/pip.conf", "Library/Application Support/pip/pip.conf", ".local/share/uv/credentials",
    ".config/pypoetry/auth.toml", "Library/Application Support/pypoetry/auth.toml", ".cargo/credentials",
    ".cargo/credentials.toml", ".gem/credentials", ".local/share/gem/credentials", ".bundle/config",
    ".composer/auth.json", ".config/composer/auth.json", ".m2/settings.xml", ".m2/settings-security.xml",
    ".gradle/gradle.properties", ".nuget/NuGet/NuGet.Config", ".config/NuGet/NuGet.Config",
    ".cache/huggingface/token", ".cache/huggingface/stored_tokens", ".huggingface", ".kaggle",
    # Databases
    ".pgpass", ".my.cnf", ".mylogin.cnf",
    # Other coding agents
    ".claude.json", ".claude/.credentials.json", ".codex/auth.json", ".gemini", ".config/github-copilot",
    ".local/share/opencode/auth.json",
    # What was typed into shells and databases, often with a password in it
    ".bash_history", ".zsh_history", ".zsh_sessions", ".local/share/fish/fish_history", ".python_history",
    ".node_repl_history", ".psql_history", ".mysql_history", ".sqlite_history", ".rediscli_history",
    # Browser profiles, mail and messages
    ".mozilla", ".thunderbird", ".config/google-chrome", ".config/chromium", ".config/BraveSoftware",
    ".config/microsoft-edge", "snap/firefox", "snap/chromium", ".var/app/org.mozilla.firefox",
    "Library/Application Support/Google/Chrome", "Library/Application Support/Chromium",
    "Library/Application Support/Firefox", "Library/Application Support/BraveSoftware",
    "Library/Application Support/Microsoft Edge", "Library/Application Support/Arc",
    "Library/Application Support/Vivaldi", "Library/Application Support/com.operasoftware.Opera",
    "Library/Safari", "Library/Cookies", "Library/HTTPStorages", "Library/Containers/com.apple.Safari",
    "Library/Mail", "Library/Messages", "Library/Group Containers", "Library/Accounts",
)
_ELSEWHERE = ("/Library/Keychains",)
# Variables with which the tools above are told of another place, and what is private there.
_NAMED_BY = {
    "XDG_CONFIG_HOME": tuple(name.removeprefix(".config/") for name in _IN_HOME if name.startswith(".config/")),
    "XDG_DATA_HOME": tuple(name.removeprefix(".local/share/") for name in _IN_HOME if name.startswith(".local/share/")),
    "CARGO_HOME": ("credentials", "credentials.toml"),
    "CODEX_HOME": ("auth.json",),
    "CLAUDE_CONFIG_DIR": (".credentials.json", ".claude.json"),
    "DOCKER_CONFIG": ("config.json",),
    "HF_HOME": ("token", "stored_tokens"),
    **dict.fromkeys((
        "GNUPGHOME", "PASSWORD_STORE_DIR", "AWS_SHARED_CREDENTIALS_FILE", "AWS_CONFIG_FILE", "AZURE_CONFIG_DIR",
        "CLOUDSDK_CONFIG", "GOOGLE_APPLICATION_CREDENTIALS", "KUBECONFIG", "GH_CONFIG_DIR", "GLAB_CONFIG_DIR", "NETRC",
        "NPM_CONFIG_USERCONFIG", "npm_config_userconfig", "PGPASSFILE", "PIP_CONFIG_FILE", "HF_TOKEN_PATH",
        "SOPS_AGE_KEY_FILE", "HISTFILE",
    ), ("",)),
}

# ``.env`` and its variants hold secrets wherever they are; a template of one does not.
ENV_FILE = r"\.[eE][nN][vV](rc|\.[^/]*)?"
ENV_TEMPLATE = r"\.[eE][nN][vV](\.[^/]*)?\.(example|sample|template|dist|defaults)"
_ENV_FILE, _ENV_TEMPLATE = re.compile(ENV_FILE), re.compile(ENV_TEMPLATE)


def is_env_file(name: str) -> bool:
    return bool(_ENV_FILE.fullmatch(name)) and not _ENV_TEMPLATE.fullmatch(name)


def credentials_in_home() -> tuple[str, ...]:
    return _IN_HOME


def credential_paths(home: Path, environment: Mapping[str, str]) -> tuple[Path, ...]:
    """Every place to keep from sandboxed commands, whether or not it exists."""
    paths = [*(home / name for name in _IN_HOME), *(Path(name) for name in _ELSEWHERE)]
    for variable, names in _NAMED_BY.items():
        for value in environment.get(variable, "").split(":" if variable == "KUBECONFIG" else "\0"):
            place = Path(value)
            # A variable set to the home folder or above would close far more than it names.
            if place.is_absolute():
                paths.extend(path for path in (place / name if name else place for name in names)
                             if not home.is_relative_to(path))
    return tuple(dict.fromkeys(paths))


__all__ = ["ENV_FILE", "ENV_TEMPLATE", "SHELL_READS_OPENLY", "credential_paths", "credentials_in_home", "is_env_file"]
