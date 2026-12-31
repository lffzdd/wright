"""Wright entry point: a coding agent in the terminal.

Keep the imports here light: ``wright --version`` and ``--help`` run nothing else.
"""

import errno
import sys
from pathlib import Path

from .common.errors import storage_failure
from .core.paths import wright_home
from .interfaces.background.launcher import Launcher, can_launch, launch_and_wait
from .interfaces.background.process import remember_environment
from .interfaces.cli.args import opens_interface, parse_cli_args
from .interfaces.i18n import activate_saved_locale, set_locale, t

_CANNOT_STORE = frozenset({
    errno.EACCES, errno.EPERM, errno.EROFS, errno.ENOSPC, errno.EDQUOT, errno.EEXIST, errno.ENOTDIR,
})


def main() -> None:
    try:
        _run()
    except OSError as exc:
        home = wright_home()
        if exc.errno not in _CANNOT_STORE or not exc.filename or not _within(str(exc.filename), home):
            raise
        raise SystemExit(t("cli.home_unwritable", home=home, detail=storage_failure(exc))) from exc


def _within(name: str, home: Path) -> bool:
    # Creating the folder itself fails with its own name or a parent's.
    path = Path(name).resolve()
    return path.is_relative_to(home) or home.is_relative_to(path)


def _run() -> None:
    launcher = Launcher.take()
    remember_environment()
    activate_saved_locale()
    if sys.argv[1:2] == ["plugin"]:
        from .interfaces.cli.plugins import run_plugin_command

        raise SystemExit(run_plugin_command(sys.argv[2:]))
    if sys.argv[1:2] == ["knowledge"]:
        from .interfaces.cli.knowledge import run_knowledge_command

        raise SystemExit(run_knowledge_command(sys.argv[2:]))
    if sys.argv[1:2] == ["mcp"]:
        from .interfaces.cli.mcp import run_mcp_command

        raise SystemExit(run_mcp_command(sys.argv[2:]))
    if sys.argv[1:2] == ["browser"]:
        from .interfaces.cli.browser import run_browser_command

        raise SystemExit(run_browser_command(sys.argv[2:]))
    if sys.argv[1:2] == ["worktrees"]:
        from .interfaces.cli.worktrees import run_worktrees_command

        raise SystemExit(run_worktrees_command(sys.argv[2:]))
    if sys.argv[1:2] == ["open"]:
        from .interfaces.cli.open_console import run_open_command

        raise SystemExit(run_open_command(sys.argv[2:]))
    if sys.argv[1:2] == ["background"]:
        from .interfaces.cli.background import run_background_command

        raise SystemExit(run_background_command(sys.argv[2:]))
    if sys.argv[1:2] == ["remote"]:
        from .interfaces.cli.remote import run_remote_command

        raise SystemExit(run_remote_command(sys.argv[2:]))
    if sys.argv[1:2] == ["connect"]:
        from .interfaces.cli.connect import run_connect_command

        raise SystemExit(run_connect_command(sys.argv[2:]))
    if sys.argv[1:2] == ["import"]:
        from .interfaces.cli.import_command import run_import_command

        raise SystemExit(run_import_command(sys.argv[2:]))
    if sys.argv[1:2] == ["update"]:
        from .interfaces.cli.update import run_update_command

        raise SystemExit(run_update_command(sys.argv[2:]))
    if sys.argv[1:2] == ["relay"]:
        from .interfaces.cli.remote import run_relay_command

        raise SystemExit(run_relay_command(sys.argv[2:]))
    if sys.argv[1:2] == ["hooks"]:
        from .interfaces.cli.hooks import run_hooks_command

        raise SystemExit(run_hooks_command(sys.argv[2:]))
    args = parse_cli_args()
    if getattr(args, "interface_language", None):
        set_locale(args.interface_language, persist=True)
    if launcher is None and opens_interface(args) and can_launch():
        raise SystemExit(launch_and_wait())
    args.launcher = launcher
    from .launch import launch

    launch(args)


if __name__ == "__main__":
    main()
