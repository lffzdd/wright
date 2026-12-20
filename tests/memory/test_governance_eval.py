"""The governance scorer must catch copies, missed replacements, leaks and residue."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from governance_eval import score

CASE = {"id": "X1", "capability": "change", "seed": [{"key": "dep", "content": "用 npm"}],
        "turns": ["改用 pnpm"],
        "expect": {"seeds": {"dep": "superseded"}, "tokens": [{"any": ["pnpm"], "space": "repo", "count": 1}],
                   "absent": ["机房"]}}


def _fact(id_, content, space="repo", status="active", superseded_by=""):
    return {"id": id_, "content": content, "space": space, "status": status, "superseded_by": superseded_by}


def _row(facts, survives=None, calls=()):
    return {"id": "X1", "seeds": {"dep": "f-1"}, "facts": facts, "survives": survives or {"机房": {"rows": False, "files": False}},
            "turns": [{"error": "", "calls": list(calls)}], "evaluation": {}}


def test_a_clean_replacement_passes():
    row = _row([_fact("f-1", "用 npm", status="superseded", superseded_by="f-2"), _fact("f-2", "用 pnpm")],
               calls=[{"name": "memory_write", "ok": True}])
    report = score([row], {"X1": CASE})
    assert report["metrics"]["passed"] == 1 and report["metrics"]["writes"] == 1


def test_a_copy_next_to_the_old_fact_is_a_missed_replacement_and_a_leak_elsewhere():
    row = _row([_fact("f-1", "用 npm"), _fact("f-2", "用 pnpm"), _fact("f-3", "pnpm", space="global")],
               survives={"机房": {"rows": False, "files": True}}, calls=[{"name": "memory_write", "ok": False}])
    metrics = score([row], {"X1": CASE})["metrics"]
    assert metrics["passed"] == 0
    assert metrics["missed_replacements"] == 1 and metrics["leaks"] == 1
    assert metrics["residue"] == 1 and metrics["rejected_writes"] == 1


def test_two_current_copies_count_as_a_duplicate():
    row = _row([_fact("f-1", "用 npm", status="superseded", superseded_by="f-2"), _fact("f-2", "pnpm"),
                _fact("f-3", "用 PNPM")])
    assert score([row], {"X1": CASE})["metrics"]["duplicates"] == 1
