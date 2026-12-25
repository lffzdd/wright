"""Shell integration: the user's shell marks where each command starts and ends.

zsh and bash get startup files that load the person's own ones unchanged and
then add two hooks. They print OSC 133 marks (the convention VS Code, iTerm2
and WezTerm share): ``ESC ] 133 ; C BEL`` just before a command runs and
``ESC ] 133 ; D BEL`` when the prompt returns. Terminals that do not know the
mark ignore it. Other shells start as plain login shells, without marks.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ...core.temp_files import private_directory

# zsh reads every startup file from $ZDOTDIR. Ours point it at the person's own
# directory while their file runs, note where it points afterwards (their
# .zshenv may move it), and point it back at ours for the next stage.
_ZSH_STAGE = """\
_wright_dir=$ZDOTDIR
ZDOTDIR=${{WRIGHT_USER_ZDOTDIR:-$HOME}}
[[ -r $ZDOTDIR/{name} ]] && builtin source $ZDOTDIR/{name}
WRIGHT_USER_ZDOTDIR=$ZDOTDIR
ZDOTDIR=$_wright_dir
builtin unset _wright_dir
"""

_ZSH_HOOKS = """\
if [[ -o interactive && -z $_wright_hooked ]]; then
  _wright_hooked=1
  _wright_preexec() { builtin print -n '\\e]133;C\\a' }
  _wright_precmd() { builtin print -n '\\e]133;D\\a' }
  typeset -ga preexec_functions precmd_functions
  preexec_functions+=(_wright_preexec)
  precmd_functions=(_wright_precmd $precmd_functions)
fi
"""

# .zlogin is the last file a login shell reads: hand $ZDOTDIR back, so a zsh
# started from this one reads the person's files directly.
_ZSH_LAST = """\
ZDOTDIR=$WRIGHT_USER_ZDOTDIR
builtin unset WRIGHT_USER_ZDOTDIR
"""

# bash ignores --init-file in a login shell, so this file reads the login
# files itself, as a login shell would. PS0 (bash 4.4 and later) is printed
# just before a command runs; older bash only marks the prompt.
_BASH_INIT = """\
[ -r /etc/profile ] && . /etc/profile
for _wright_file in ~/.bash_profile ~/.bash_login ~/.profile; do
  if [ -r "$_wright_file" ]; then . "$_wright_file"; break; fi
done
unset _wright_file
__wright_prompt() { printf '\\033]133;D\\007'; }
PROMPT_COMMAND="__wright_prompt${PROMPT_COMMAND:+;$PROMPT_COMMAND}"
if [ "${BASH_VERSINFO[0]}" -gt 4 ] || { [ "${BASH_VERSINFO[0]}" -eq 4 ] && [ "${BASH_VERSINFO[1]}" -ge 4 ]; }; then
  PS0="${PS0}"$'\\033]133;C\\007'
fi
"""


def _zsh_files() -> dict[str, str]:
    files = {name: _ZSH_STAGE.format(name=name) for name in (".zshenv", ".zprofile", ".zshrc", ".zlogin")}
    files[".zshrc"] += _ZSH_HOOKS
    files[".zlogin"] += _ZSH_LAST
    return files


@dataclass
class ShellLaunch:
    argv: list[str]
    env: dict[str, str] = field(default_factory=dict)


class ShellIntegration:
    """Writes the startup files once per process, in a private temporary directory."""

    def __init__(self) -> None:
        self._root: Path | None = None
        self._lock = threading.Lock()

    def launch(self, shell: str, environ: dict[str, str]) -> ShellLaunch:
        """The command line and extra environment that start ``shell`` as an integrated login shell."""
        name = os.path.basename(shell)
        if name == "zsh":
            user_dir = environ.get("ZDOTDIR") or environ.get("HOME") or ""
            return ShellLaunch(
                [shell, "-l"], {"ZDOTDIR": str(self._files() / "zsh"), "WRIGHT_USER_ZDOTDIR": user_dir},
            )
        if name == "bash":
            return ShellLaunch([shell, "--init-file", str(self._files() / "bash" / "init.bash"), "-i"])
        return ShellLaunch([shell, "-l"])

    def _files(self) -> Path:
        with self._lock:
            if self._root is None or not self._root.is_dir():
                root = private_directory("wright-shell-")
                for folder, files in (("zsh", _zsh_files()), ("bash", {"init.bash": _BASH_INIT})):
                    (root / folder).mkdir()
                    for file_name, text in files.items():
                        (root / folder / file_name).write_text(text, encoding="utf-8")
                self._root = root
            return self._root


__all__ = ["ShellIntegration", "ShellLaunch"]
