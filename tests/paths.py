"""Source-tree locations for tests that read the package on disk."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
PACKAGE_ROOT = SRC_ROOT / "wright"


def direct_python(env: dict[str, str]) -> tuple[str, dict[str, str]]:
    """The interpreter and environment that make ``Popen.pid`` the process that runs the code.

    ``python.exe`` of a Windows venv only starts the real one as its child, so its
    process id names nobody. ``multiprocessing`` starts its children the same way.
    """
    if sys.platform != "win32":
        return sys.executable, env
    return sys._base_executable, {**env, "__PYVENV_LAUNCHER__": sys.executable}
