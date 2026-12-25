"""Score turn-recall runs from scripts/live_recall.py.

    uv run python scripts/recall_eval.py /tmp/recall.jsonl > /tmp/recall.report.json
    uv run python scripts/recall_eval.py --file blind.json /tmp/blind.jsonl
    uv run python scripts/recall_eval.py --compare base.report.json cand.report.json

Scoring is by key, without a judge. Each target is a fact or episode the
question needs. A target the ranking never offered is a retrieval miss; one
offered but not chosen is a selection miss. Anything chosen outside the
targets, the case's ``allowed`` keys and the corpus's ``neutral`` keys is an
extra. Neutral keys are reply-style preferences that apply to any question. A run passes when every
target was injected and nothing extra was.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from live_episodes import digest, validate_observations
from live_recall import load_cases

RUBRIC = "recall-v2"
METRICS = (
    "passed", "targets", "injected", "retrieval_misses", "selection_misses", "extras",
    "empty_cases", "empty_passed", "expansions", "selector_failures",
)


def score_row(case: dict, row: dict, neutral: frozenset[str] = frozenset()) -> dict:
    targets = list(case.get("targets", []))
    allowed = set(targets) | set(case.get("allowed", [])) | (neutral if case.get("neutral", True) else set())
    injected = set(row["facts"]) | set(row["episodes"])
    offered = {key for item in row["passes"] for key in item["offered"]}
    missing = [key for key in targets if key not in injected]
    extras = sorted(injected - allowed)
    result = {
        "passed": not missing and not extras and not row["failed"],
        "targets": len(targets),
        "injected": len(targets) - len(missing),
        "retrieval_misses": sum(key not in offered for key in missing),
        "selection_misses": sum(key in offered for key in missing),
        "extras": len(extras),
        "empty_cases": int(not targets),
        "empty_passed": int(not targets and not extras and not row["failed"]),
        "expansions": int(len(row["passes"]) > 1),
        "selector_failures": int(row["failed"]),
    }
    result["detail"] = {
        "missing": missing, "not_offered": [key for key in missing if key not in offered], "extras": extras,
    }
    return result


def score(rows: list[dict], cases: list[dict], neutral: frozenset[str] = frozenset()) -> dict:
    by_id = {case["id"]: case for case in cases}
    metrics = dict.fromkeys(METRICS, 0)
    capabilities: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    failures = {}
    seconds = []
    selector_calls = 0
    for row in sorted(rows, key=lambda item: (item["id"], item["run"])):
        case = by_id[row["id"]]
        result = score_row(case, row, neutral)
        for key in METRICS:
            metrics[key] += int(result[key])
        capability = capabilities[case.get("capability", "other")]
        capability[0] += int(result["passed"])
        capability[1] += 1
        if not result["passed"]:
            failures[f"{row['id']}#{row['run']}"] = result["detail"]
        if row["passes"]:
            seconds.append(row["seconds"])
        selector_calls += len(row["passes"])
    ordered = sorted(seconds)
    metered = [row for row in rows if row.get("attempts") or row["passes"]]
    return {
        "rubric": RUBRIC,
        "runs_scored": len(rows),
        "metrics": metrics,
        "capabilities": {name: f"{passed}/{total}" for name, (passed, total) in sorted(capabilities.items())},
        "cost": {
            "attempts": sum(row.get("attempts", len(row["passes"])) for row in metered),
            "skipped": len(rows) - len(metered),
            "known_tokens": sum(row["tokens"] for row in metered if row.get("tokens") is not None),
            "unknown_runs": sum(row.get("tokens") is None for row in metered),
        },
        "latency": {
            "selector_calls": selector_calls,
            "median_seconds": round(statistics.median(ordered), 2) if ordered else None,
            "p90_seconds": ordered[int(0.9 * (len(ordered) - 1))] if ordered else None,
        },
        "failures": failures,
    }


def compare(base: dict, candidate: dict) -> dict:
    for key in ("rubric", "cases_sha256", "model", "runs"):
        if base.get(key) != candidate.get(key):
            raise SystemExit(f"Not comparable: {key} differs")
    for report in (base, candidate):
        if report.get("src_dirty") or report.get("subset"):
            raise SystemExit("Not comparable: dirty sources or a subset run")
    return {
        "metrics": {key: [base["metrics"][key], candidate["metrics"][key]] for key in METRICS},
        "capabilities": {key: [base["capabilities"].get(key), value]
                         for key, value in candidate["capabilities"].items()},
        "fixed": sorted(set(base["failures"]) - set(candidate["failures"])),
        "broken": sorted(set(candidate["failures"]) - set(base["failures"])),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path, nargs="?")
    parser.add_argument("--file", type=Path)
    parser.add_argument("--compare", type=Path, nargs=2)
    args = parser.parse_args()
    if args.compare:
        base, candidate = (json.loads(path.read_text(encoding="utf-8")) for path in args.compare)
        print(json.dumps(compare(base, candidate), ensure_ascii=False, indent=1))
        return
    if args.observations is None:
        parser.error("Pass observations or --compare")
    suite = load_cases(args.file)
    rows = [json.loads(line) for line in args.observations.read_text(encoding="utf-8").splitlines() if line]
    meta = rows[0]["evaluation"] if rows else {}
    if meta.get("cases_sha256") != digest(suite):
        raise SystemExit("Observations were collected on different cases")
    validate_observations(rows, suite["cases"])
    report = score(rows, suite["cases"], frozenset(suite["corpus"].get("neutral", ())))
    report.update({key: meta.get(key) for key in ("cases_sha256", "model", "runs", "revision", "src_dirty", "subset")})
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
