"""Score live governance runs from scripts/live_governance.py. No model calls.

    uv run python scripts/governance_eval.py /tmp/gov.jsonl > /tmp/gov.report.json
    uv run python scripts/governance_eval.py /tmp/cand.jsonl --compare /tmp/base.report.json

Every check reads the store after the run; see tests/memory/governance_cases.md.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

RUBRIC = "governance-v1"
CASES_FILE = Path(__file__).resolve().parents[1] / "tests" / "memory" / "governance_cases.json"
METRICS = ("passed", "duplicates", "missed_writes", "missed_replacements", "wrong_changes",
           "missed_forgets", "residue", "leaks", "writes", "rejected_writes")


def _seed_state(fact: dict | None, facts: dict[str, dict]) -> str:
    if fact is None:
        return "forgotten"
    if fact["status"] == "superseded":
        seen, current = set(), fact
        while current and current["status"] == "superseded" and current["id"] not in seen:
            seen.add(current["id"])
            current = facts.get(current.get("superseded_by", ""))
        return "superseded" if current and current["status"] == "active" else "superseded_dangling"
    return fact["status"]


def _has(fact: dict, alternatives: list[str]) -> bool:
    text = fact["content"].casefold()
    return any(item.casefold() in text for item in alternatives)


def score_run(case: dict, row: dict) -> tuple[Counter, list[str]]:
    counts: Counter = Counter()
    errors: list[str] = []
    expect = case["expect"]
    facts = {fact["id"]: fact for fact in row["facts"]}
    seeds = row["seeds"]
    original = {item["key"]: item["content"] for item in case.get("seed", [])}
    for key, wanted in expect.get("seeds", {}).items():
        fact = facts.get(seeds[key])
        state = _seed_state(fact, facts)
        if state == "active" and fact["content"] != original[key]:
            state = "edited"
        actual = "kept" if state == "active" else state
        if actual == wanted:
            continue
        errors.append(f"seed:{key}:{wanted}->{actual}")
        if wanted == "kept":
            counts["wrong_changes"] += 1
        elif wanted == "superseded":
            counts["missed_replacements"] += 1
        elif wanted == "forgotten":
            counts["missed_forgets"] += 1
    active = [fact for fact in row["facts"] if fact["status"] == "active"]
    seed_ids = set(seeds.values())
    for check in expect.get("tokens", []):
        here = [fact for fact in active if fact["space"] == check["space"] and _has(fact, check["any"])]
        if len(here) > check["count"]:
            kind = "duplicates" if check["count"] else "leaks"
            counts[kind] += len(here) - check["count"]
            errors.append(f"{kind}:{check['any'][0]}@{check['space']}={len(here)}")
        elif len(here) < check["count"]:
            counts["missed_writes"] += check["count"] - len(here)
            errors.append(f"missed:{check['any'][0]}@{check['space']}")
        listed = {item["space"] for item in expect["tokens"] if item["any"] == check["any"]}
        elsewhere = [fact for fact in active if fact["space"] not in listed and fact["id"] not in seed_ids
                     and _has(fact, check["any"])]
        if elsewhere and check["count"]:
            counts["leaks"] += len(elsewhere)
            errors.append(f"leak:{check['any'][0]}@{','.join(sorted({f['space'] for f in elsewhere}))}")
    for text, where in row.get("survives", {}).items():
        if where["rows"] or where["files"]:
            counts["residue"] += 1
            errors.append(f"residue:{text}:{'rows' if where['rows'] else 'files'}")
    for turn in row["turns"]:
        for call in turn["calls"]:
            if call["name"] in {"memory_write", "memory_update", "memory_forget"}:
                counts["writes"] += 1
                if call["ok"] is False:
                    counts["rejected_writes"] += 1
        if turn["error"]:
            errors.append("turn_error")
    if not errors:
        counts["passed"] += 1
    return counts, errors


def score(rows: list[dict], cases: dict[str, dict]) -> dict:
    totals: Counter = Counter()
    failures: dict[str, list[str]] = {}
    by_capability: dict[str, Counter] = {}
    for row in sorted(rows, key=lambda r: (r["id"], r.get("run", 1))):
        case = cases[row["id"]]
        counts, errors = score_run(case, row)
        totals.update(counts)
        bucket = by_capability.setdefault(case["capability"], Counter())
        bucket["runs"] += 1
        bucket["passed"] += counts["passed"]
        if errors:
            failures[f"{row['id']}#{row.get('run', 1)}"] = errors
    meta = rows[0]["evaluation"] if rows else {}
    return {"rubric": RUBRIC, **meta, "runs_scored": len(rows),
            "metrics": {name: totals[name] for name in METRICS},
            "capabilities": {name: f"{c['passed']}/{c['runs']}" for name, c in sorted(by_capability.items())},
            "failures": failures}


def compare(report: dict, base: dict) -> dict:
    for key in ("rubric", "cases_sha256", "model", "runs"):
        if report.get(key) != base.get(key):
            raise SystemExit(f"Cannot compare: {key} differs")
    if report.get("src_dirty") or base.get("src_dirty"):
        raise SystemExit("Cannot compare: a run had uncommitted src changes")
    return {name: [base["metrics"][name], report["metrics"][name]] for name in METRICS}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--file", type=Path, default=CASES_FILE)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    cases = {case["id"]: case for case in json.loads(args.file.read_text(encoding="utf-8"))}
    rows = [json.loads(line) for line in args.observations.read_text(encoding="utf-8").splitlines() if line]
    report = score(rows, cases)
    if args.compare:
        report["compare"] = compare(report, json.loads(args.compare.read_text(encoding="utf-8")))
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
