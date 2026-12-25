"""Several Wrights that open the same new project at the same moment."""

from __future__ import annotations

import subprocess
import sys

import pytest

_START = """
import sys
from pathlib import Path
{imports}
path = Path(sys.argv[1])
print("ready", flush=True)
sys.stdin.readline()
{open}
"""
_STORES = {
    "autonomy": (
        "from wright.infrastructure.persistence.autonomy_store import AutonomyStore",
        "AutonomyStore(path, session_id='s', workspace_dir=path.parent).close()",
    ),
    "knowledge": (
        "from wright.infrastructure.knowledge.sqlite_store import SqliteKnowledgeStore",
        "SqliteKnowledgeStore(path).documents()",
    ),
    "usage": (
        "from wright.infrastructure.llm.usage_ledger import UsageLedger",
        "UsageLedger(path)._open().close()",
    ),
}


@pytest.mark.parametrize("store", _STORES)
def test_a_new_database_can_be_created_by_several_processes_at_once(store, tmp_path):
    imports, opening = _STORES[store]
    script = _START.format(imports=imports, open=opening)
    for attempt in range(4):
        path = tmp_path / f"{attempt}.sqlite3"
        started = [
            subprocess.Popen(
                [sys.executable, "-c", script, str(path)], text=True,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            for _ in range(6)
        ]
        for process in started:
            assert process.stdout.readline() == "ready\n"
        for process in started:
            process.stdin.write("\n")
            process.stdin.flush()
        errors = [process.communicate(timeout=30)[1] for process in started]
        assert [error.strip().splitlines()[-1] for error in errors if error.strip()] == []
        assert [process.returncode for process in started] == [0] * 6
