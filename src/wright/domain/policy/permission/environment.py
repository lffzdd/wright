"""Which variables of the user's environment a sandboxed command gets.

Programs are set up through them, so what works in the user's terminal should
work here. Kept back are secrets, which a command could send away, and what
would lead the command out of the folders the sandbox gives it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import urlsplit

from ..memory.secrets import find_secrets

_SECRET_NAME = re.compile(
    r"KEY|TOKEN|SECRET|PASSW|PASSPHRASE|CREDENTIAL|COOKIE|(?:^|_)(?:AUTH|PASS|PWD|PAT|JWT|DSN)(?:_|$)", re.IGNORECASE)
# The name of a place or of a key, not the secret itself.
_NOT_SECRET_NAME = re.compile(r"(?:FILE|PATH|DIR|NAME)$", re.IGNORECASE)
# As in TOKENIZERS_PARALLELISM=false and MAX_TOKENS=4096.
_PLAIN_VALUE = re.compile(r"true|false|yes|no|on|off|\d{1,6}", re.IGNORECASE)
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# Not the user's settings for programs, but the state of the terminal and the desktop they started Wright in.
_NOT_SETTINGS = re.compile(
    r"HOME|PWD|OLDPWD|SHLVL|_|TMPDIR|TMP|TEMP|USERPROFILE|APPDATA|LOCALAPPDATA|SSH_\w+|GPG_\w+|DISPLAY|WAYLAND_DISPLAY"
    r"|DBUS_\w+|XDG_\w+|XPC_\w+|__CF\w+|LaunchInstanceID|SECURITYSESSIONID|ELECTRON_\w+|WRIGHT_\w+|UV|UV_RUN_\w+"
    # What decides how a shell or a program starts could make every command do something else.
    r"|ENV|BASH_ENV|BASH_FUNC_.*|BASHOPTS|SHELLOPTS|PROMPT_COMMAND|PS\d|IFS|CDPATH|ZDOTDIR|LD_\w+|DYLD_\w+"
    r"|PYTHONHOME|PYTHONSTARTUP|GIT_(?!AUTHOR_|COMMITTER_)\w+"
    # The sandbox has a proxy of its own.
    r"|\w+_PROXY",
    re.IGNORECASE,
)
# Where tools keep what they install and download: the user's folders are closed for writing, and a command has its own.
_TOOL_FOLDERS = re.compile(
    r"\w*CACHE(?:_?(?:DIR|FOLDER|HOME|PATH))?|NPM_CONFIG_\w+|PNPM_HOME|COREPACK_HOME|BUN_INSTALL\w*|DENO_DIR|DENO_INSTALL\w*"
    r"|CARGO_HOME|CARGO_TARGET_DIR|RUSTUP_HOME|GOPATH|GOBIN|GOMODCACHE|GOPROXY|GOENV|GRADLE_USER_HOME|NUGET_PACKAGES"
    r"|COMPOSER_HOME|GEM_HOME|BUNDLE_PATH|BUNDLE_USER_\w+|CP_HOME_DIR|UV_\w+_DIR|POETRY_\w+_DIR|PIPX_\w+|PIP_USER"
    r"|MPLCONFIGDIR|JUPYTER_\w+_DIR|IPYTHONDIR|HF_HOME|TORCH_HOME|CCACHE_DIR|HISTFILE",
    re.IGNORECASE,
)


def is_secret_variable(name: str, value: str) -> bool:
    """Whether a variable looks like it holds a secret, by its name or by what is in it."""
    if not value or _PLAIN_VALUE.fullmatch(value):
        return False
    if _SECRET_NAME.search(name) and not _NOT_SECRET_NAME.search(name):
        return True
    return _password_in_address(value) if "://" in value else bool(find_secrets(value))


def _password_in_address(value: str) -> bool:
    """Of a server elsewhere: ``postgres:postgres`` on this computer is how development databases are set up."""
    try:
        address = urlsplit(value)
        if address.password:
            return address.hostname not in _LOCAL_HOSTS
    except ValueError:
        return True
    return bool(find_secrets(value))


def _is_setting(name: str) -> bool:
    return not (_NOT_SETTINGS.fullmatch(name) or _TOOL_FOLDERS.fullmatch(name))


def settings_for_commands(environment: Mapping[str, str]) -> dict[str, str]:
    """The variables a sandboxed command may have."""
    return {name: value for name, value in environment.items() if _is_setting(name) and not is_secret_variable(name, value)}


def withheld_variables(environment: Mapping[str, str]) -> tuple[str, ...]:
    """Names of the variables kept back because they look like secrets."""
    return tuple(sorted(name for name, value in environment.items() if _is_setting(name) and is_secret_variable(name, value)))


__all__ = ["is_secret_variable", "settings_for_commands", "withheld_variables"]
