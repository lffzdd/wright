"""Read ``--permission-mode``, ``--allow``, ``--deny`` and ``--add-dir``."""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

from ..application.permission.start import StartPermissions, folder_rules
from ..core.true_paths import resolved
from ..domain.policy.permission.rule_names import rule_for_run
from ..domain.policy.permission.settings import PermissionRule
from .i18n import t


def start_permissions(args: argparse.Namespace, *, for_run_only: bool = False) -> StartPermissions:
    """What these options ask for. One that would do nothing ends the program before a session starts."""
    given = (
        ("--permission-mode", args.permission_mode), ("--allow", args.allow), ("--deny", args.deny), ("--add-dir", args.add_dir),
    )
    return StartPermissions(
        mode=args.permission_mode,
        allow=(*_rules(args.allow, "allow"), *folder_rules(_folder(text) for text in args.add_dir)),
        deny=_rules(args.deny, "deny"),
        options=tuple(name for name, value in given if value),
        for_run_only=for_run_only,
    )


def _rules(texts: list[str], effect: str) -> tuple[PermissionRule, ...]:
    rules = []
    for text in texts:
        try:
            rules.append(replace(rule_for_run(text, effect), lifetime="run"))
        except (TypeError, ValueError) as exc:
            raise SystemExit(t("cli.once.bad_rule", option=f"--{effect}", rule=text, reason=str(exc))) from exc
    return tuple(rules)


def _folder(text: str) -> Path:
    folder = resolved(Path(text).expanduser())
    if not folder.is_dir():
        raise SystemExit(t("cli.no_such_folder", path=text))
    return folder


__all__ = ["start_permissions"]
