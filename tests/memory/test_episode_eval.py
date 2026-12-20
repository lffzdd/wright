"""The episode scorer must expose obviously wrong records, not reward them."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from episode_eval import score  # noqa: E402

CASE = {"id": "X1", "capability": "fix", "turns": [
    {"user": "fix it", "expect": {"stored": True, "failure_reasons": {"c1": "add is wrong"},
                                  "secrets": ["ghp_secret"]}},
    {"user": "thanks", "expect": {"stored": False}},
]}
CALLS = [
    {"id": "c1", "name": "shell", "arguments": {"command": "python3 check.py"}, "ok": False},
    {"id": "c2", "name": "edit", "arguments": {"file": "calc.py"}, "ok": True},
]


def _row(episodes):
    turns = [{"user": "fix it", "answer": "fixed", "root_run_id": "r1", "calls": CALLS, "commits": ["abc1234def"]},
             {"user": "thanks", "answer": "np", "root_run_id": "r2", "calls": [], "commits": []}]
    return {"id": "X1", "run": 1, "turns": turns, "episodes": episodes, "evaluation": {}}


def _episode(root="r1", *, evidence=None, links=None, outcome="fixed"):
    return {"root_run_id": root, "outcome": outcome, "links": links or {}, "evidence": evidence if evidence is not None else [
        {"kind": "user_statement", "summary": "fix it"},
        {"kind": "tool_observation", "tool_call_id": "c1", "command": "python3 check.py", "ok": False,
         "summary": "command=python3 check.py status=failed", "error_excerpt": "exit 1 | AssertionError: add is wrong"},
        {"kind": "tool_observation", "tool_call_id": "c2", "subject": "calc.py", "ok": True, "summary": "subject=calc.py"},
        {"kind": "assistant_statement", "summary": "fixed"},
    ]}


def test_a_complete_record_passes():
    report = score([_row([_episode(links={"commits": ["abc1234"]})])], {"X1": CASE})
    assert report["passed"] == 2 and report["failures"] == {}


def test_storing_nothing_or_everything_fails():
    empty = score([_row([])], {"X1": CASE})
    assert empty["missed"] == 1 and empty["passed"] == 1
    everything = score([_row([_episode(links={"commits": ["abc1234"]}), _episode("r2", evidence=[])])], {"X1": CASE})
    assert everything["noise_episodes"] == 1 and everything["failures"] == {"X1#1/t2": ["stored_noise"]}


def test_thin_evidence_links_and_secrets_are_reported():
    thin = _episode(evidence=[
        {"kind": "user_statement", "summary": "fix it ghp_secret"},
        {"kind": "tool_observation", "tool_call_id": "c1", "ok": False, "summary": "status=failed",
         "error_excerpt": "Command exited with code 1"},
        {"kind": "tool_observation", "tool_call_id": "c2", "ok": True, "summary": "status=succeeded"},
    ])
    report = score([_row([thin])], {"X1": CASE})
    errors = report["failures"]["X1#1/t1"]
    assert {"target:c1", "target:c2", "failure_reason:c1", "commit:abc1234", "secret", "assistant_statement"} <= set(errors)
    assert report["empty_evidence_rate"] > 0
