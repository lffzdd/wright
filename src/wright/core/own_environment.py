"""Keep Wright's own virtual environment out of the projects it works on."""

from __future__ import annotations

import os
import sys
from collections.abc import MutableMapping
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parents[1]


def leave_own_environment(environ: MutableMapping[str, str], workspace: Path, prefix: str = sys.prefix) -> None:
    """Undo what ``uv run`` or activating the environment of a Wright checkout did to ``environ``.

    Otherwise ``python`` in every project is the one that runs Wright, with
    Wright's packages, and what is installed for the project ends up there.
    An environment that Wright was installed into is the user's own and stays.
    """
    own = Path(prefix).resolve()
    checkout = own.parent
    if not (own / "pyvenv.cfg").is_file() or _PACKAGE.is_relative_to(own) or not _PACKAGE.is_relative_to(checkout):
        return
    if workspace.resolve().is_relative_to(checkout):
        return
    folders = [folder for folder in environ.get("PATH", "").split(os.pathsep) if not folder or Path(folder).resolve().parent != own]
    environ["PATH"] = os.pathsep.join(folders)
    if environ.get("VIRTUAL_ENV") and Path(environ["VIRTUAL_ENV"]).resolve() == own:
        del environ["VIRTUAL_ENV"]
        # The one that was active before ``uv run`` is next in line.
        active = next((Path(folder).parent for folder in folders if folder and (Path(folder).parent / "pyvenv.cfg").is_file()), None)
        if active is not None:
            environ["VIRTUAL_ENV"] = str(active)


__all__ = ["leave_own_environment"]
