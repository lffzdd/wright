"""End running commands when Wright itself is killed.

A normal exit terminates them, but ``kill -9``, a crash or the out-of-memory
killer gives Wright no chance to. Commands run in their own sessions, so they
would go on changing files with nobody watching. A small shell therefore holds
the reading end of a pipe: it is told which process groups are running, and
the pipe closes with Wright however Wright ends.

Windows needs none of this; its job objects end with the process holding them.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading

logger = logging.getLogger(__name__)

# "+ 123" adds a process group and "- 123" removes it; end of input ends the rest.
# ``-s`` is the only form that dash, /bin/sh on Debian and Ubuntu, takes together with ``--``.
WATCH = """
groups=' '
while read -r change group; do
  case "$change" in
    +) groups="$groups$group " ;;
    -) case "$groups" in *" $group "*) groups="${groups%% $group *} ${groups#* $group }" ;; esac ;;
  esac
done
for group in $groups; do kill -s TERM -- "-$group"; done
[ "$groups" = ' ' ] || sleep 1
for group in $groups; do kill -s KILL -- "-$group"; done
"""


class OrphanGuard:
    """One watcher for all commands of this process, started with the first command."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._groups: set[int] = set()
        self._watcher: subprocess.Popen | None = None

    def add(self, group: int) -> None:
        if sys.platform == "win32":
            return
        with self._lock:
            self._groups.add(group)
            self._tell(f"+ {group}\n")

    def remove(self, group: int) -> None:
        with self._lock:
            if group in self._groups:
                self._groups.discard(group)
                self._tell(f"- {group}\n")

    def _tell(self, change: str) -> None:
        try:
            if self._watcher is not None and self._watcher.poll() is None:
                self._watcher.stdin.write(change.encode())
                return
            self._watcher = subprocess.Popen(
                ["/bin/sh", "-c", WATCH], cwd="/", bufsize=0, start_new_session=True,
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            self._watcher.stdin.write("".join(f"+ {group}\n" for group in self._groups).encode())
        except OSError as exc:
            # Commands still work and still end with a normal exit.
            logger.warning("orphan_guard_unavailable error_type=%s", type(exc).__name__)


orphan_guard = OrphanGuard()


__all__ = ["OrphanGuard", "orphan_guard"]
