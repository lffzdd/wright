"""Exercise interpreter shutdown with the native watcher actually running."""

import subprocess
import sys


def test_process_exits_cleanly_with_active_watcher(tmp_path):
    script = """
from pathlib import Path
import threading
import time
from wright.infrastructure.knowledge.file_watch import watch_paths

changed = threading.Event()
def notify(stopped):
    if not stopped:
        changed.set()

assert watch_paths([Path.cwd()], notify)
for i in range(20):
    Path("sample.md").write_text(str(i))
    if changed.wait(0.5):
        break
assert changed.is_set()
time.sleep(0.25)  # Let the thread return to the native wait.
"""
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr
