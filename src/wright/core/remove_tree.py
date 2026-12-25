"""Delete a folder that may hold read-only files or folders."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path


def remove_tree(path: Path) -> None:
    """Delete what is at ``path`` as far as possible. Never raises, and never follows a link."""
    try:
        if stat.S_ISDIR(path.lstat().st_mode):
            shutil.rmtree(path, onerror=_retry_writable)
        else:
            path.unlink()
    except OSError:
        return


def _retry_writable(remove, path, _error) -> None:
    try:
        # Go makes the folders of its modules read-only.
        os.chmod(Path(path).parent, 0o700)
        if not os.path.islink(path):
            # Git makes its objects read-only, and Windows deletes no read-only file.
            os.chmod(path, 0o700)
        remove(path)
    except (OSError, TypeError):
        return


__all__ = ["remove_tree"]
