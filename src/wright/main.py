"""Wright entry point: a coding agent in the terminal.

Keep the imports here light: ``wright --version`` and ``--help`` run nothing else.
"""

from .interfaces.cli.args import parse_cli_args
from .interfaces.i18n import activate_saved_locale, set_locale


def main() -> None:
    activate_saved_locale()
    args = parse_cli_args()
    if getattr(args, "interface_language", None):
        set_locale(args.interface_language, persist=True)
    from .launch import launch

    launch(args)


if __name__ == "__main__":
    main()
