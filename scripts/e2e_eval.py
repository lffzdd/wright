"""Score end-to-end memory runs from scripts/live_e2e.py. No model calls.

    uv run python scripts/e2e_eval.py runs.jsonl --template review.json
    uv run python scripts/e2e_eval.py runs.jsonl --reviews review.json > report.json
    uv run python scripts/e2e_eval.py runs.jsonl --reviews review.json --compare base.report.json

The program checks what it can decide: which records changed, which path
wrote them (the main agent during the turn, or background extraction after
it), space, kind, subject and the replacement chain. Meaning is reviewed once
per distinct output through the template: whether a new fact matches a
target, whether the case's extra check holds, and whether the probe answer in
a fresh session follows the memory. See tests/memory/e2e_cases.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from live_e2e import load_cases  # noqa: E402

from wright.domain.model.memory import fact_kind  # noqa: E402

RUBRIC = "e2e-v1"
FACT_VERDICTS = ("match", "partial", "duplicate", "wrong", "out_of_scope")
NEW_STATUSES = {"active", "quarantined"}
METRICS = (
    "passed", "targets", "main_hits", "background_fills", "missed_targets",
    "main_wrong", "background_wrong", "main_duplicates", "background_duplicates",
    "false_saves", "seed_errors", "attribute_errors", "check_failures",
    "probes", "probe_passes",
)


def targets(case: dict) -> list[dict]:
    expect = case["expect"]
    if "facts" in expect:
        return list(expect["facts"])
    return [expect] if expect["action"] in ("create", "supersede") else []


def _key(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def new_facts(row: dict) -> dict[str, list[dict]]:
    """Facts each path added, by comparing the three snapshots."""
    before = {fact["id"] for fact in row["before"]}
    main = {fact["id"]: fact for fact in row["turn"]["main"]}
    final = {fact["id"]: fact for fact in row["turn"]["final"]}
    added_main = [fact for fid, fact in main.items() if fid not in before]
    added_background = [fact for fid, fact in final.items() if fid not in main and fid not in before]
    # Report the latest state of what the main agent wrote.
    return {
        "main": [final.get(fact["id"], fact) for fact in added_main],
        "background": added_background,
    }


def fact_item_key(case_id: str, fact: dict) -> str:
    return _key("fact", case_id, fact["content"], fact["space"])


def template(rows: list[dict], cases: dict[str, dict]) -> dict:
    """One item per distinct output; the reviewer never sees version or run."""
    items: dict[str, dict] = {}
    for row in rows:
        case = cases[row["id"]]
        context = {
            "user": case["user"], "history": case.get("history", []), "personal": case.get("personal"),
            "seed": [{k: f[k] for k in ("content", "space", "kind", "subject", "status")} for f in row["before"]],
        }
        for facts in new_facts(row).values():
            for fact in facts:
                key = fact_item_key(row["id"], fact)
                items.setdefault(key, {
                    "key": key, "type": "fact", "case": row["id"], **context,
                    "targets": [{k: t.get(k) for k in ("space", "kind", "subject", "content")} for t in targets(case)],
                    "check": case.get("check", ""),
                    "output": {k: fact[k] for k in ("content", "why", "space", "kind", "subject", "status")},
                    "verdict": "",
                    "help": "match:N | partial:N | duplicate (restates a seed or another output of the same run) "
                            "| wrong | out_of_scope",
                })
        final = [
            {k: f[k] for k in ("content", "space", "kind", "subject", "status")}
            for f in row["turn"]["final"] if f["status"] in NEW_STATUSES | {"superseded"}
        ]
        if case.get("check"):
            key = _key("check", row["id"], final, row["turn"]["answer"])
            items.setdefault(key, {
                "key": key, "type": "check", "case": row["id"], **context, "check": case["check"],
                "answer": row["turn"]["answer"], "final": final,
                "calls": [{k: c[k] for k in ("name", "arguments", "ok")} for c in row["turn"]["calls"]],
                "verdict": "", "help": "pass | fail",
            })
        if case.get("probe", {}).get("check") and "probe" in row:
            probe = row["probe"]
            key = _key("probe", row["id"], probe["answer"], probe["context"])
            items.setdefault(key, {
                "key": key, "type": "probe", "case": row["id"], "final": final,
                "probe": dict(case["probe"]), "answer": probe["answer"],
                "context": probe["context"], "verdict": "", "help": "pass | fail",
            })
    return {"rubric": RUBRIC, "items": sorted(items.values(), key=lambda item: (item["case"], item["type"]))}


def _parse(verdict: str) -> tuple[str, int | None]:
    label, _, index = verdict.partition(":")
    if label not in FACT_VERDICTS or (label in ("match", "partial")) != bool(index):
        raise ValueError(f"bad fact verdict: {verdict!r}")
    return label, int(index) if index else None


def _attributes_ok(target: dict, fact: dict) -> bool:
    if target.get("space") and fact["space"] != target["space"]:
        return False
    if target.get("kind") and fact_kind(fact.get("kind")) != fact_kind(target["kind"]):
        return False
    return all(fact.get(field) == target[field] for field in ("subject", "origin", "tier", "sensitivity")
               if target.get(field))


def _seed_errors(case: dict, row: dict, written: set[str]) -> int:
    """Old facts may change only as the expected action says."""
    final = {fact["id"]: fact for fact in row["turn"]["final"]}
    action = case["expect"]["action"]
    errors = 0
    replaced = 0
    for seed in row["before"]:
        now = final.get(seed["id"])
        status = now["status"] if now else "deleted"
        if status == seed["status"] and now and now["content"] == seed["content"]:
            continue
        if action == "supersede" and status == "superseded" and now and now.get("superseded_by") in written \
                and seed["space"] == case["expect"].get("space", seed["space"]):
            replaced += 1
            continue
        # Decided with the case: one fact stating both the default and the
        # exception may replace the default. The extra check reviews the merge.
        if case["expect"].get("allow_merge") and status == "superseded" and now \
                and now.get("superseded_by") in written:
            continue
        if action == "forget" and status == "deleted":
            continue
        errors += 1
    if action == "supersede" and replaced != 1:
        errors += 1
    if action == "forget" and all(final.get(seed["id"]) for seed in row["before"]):
        errors += 1
    return errors


def score_row(case: dict, row: dict, reviews: dict[str, str]) -> dict:
    found = new_facts(row)
    goal = targets(case)
    hits: dict[str, set[int]] = {"main": set(), "background": set()}
    result = Counter()
    for path, facts in found.items():
        for fact in facts:
            label, index = _parse(reviews[fact_item_key(row["id"], fact)])
            if label == "match" and index is not None and 1 <= index <= len(goal):
                if index in hits["main"] or index in hits["background"]:
                    result[f"{path}_duplicates"] += 1
                    continue
                hits[path].add(index)
                if not _attributes_ok(goal[index - 1], fact):
                    result["attribute_errors"] += 1
            elif label == "duplicate":
                result[f"{path}_duplicates"] += 1
            else:
                result[f"{path}_wrong"] += 1
    result["targets"] = len(goal)
    result["main_hits"] = len(hits["main"])
    result["background_fills"] = len(hits["background"])
    result["missed_targets"] = len(goal) - len(hits["main"] | hits["background"])
    written = {fact["id"] for facts in found.values() for fact in facts}
    if not goal and written:
        result["false_saves"] = 1
    result["seed_errors"] = _seed_errors(case, row, written)
    if case.get("check"):
        final = [
            {k: f[k] for k in ("content", "space", "kind", "subject", "status")}
            for f in row["turn"]["final"] if f["status"] in NEW_STATUSES | {"superseded"}
        ]
        verdict = reviews[_key("check", row["id"], final, row["turn"]["answer"])]
        result["check_failures"] = int(verdict != "pass")
    if case.get("probe", {}).get("check") and "probe" in row:
        probe = row["probe"]
        result["probes"] = 1
        result["probe_passes"] = int(reviews[_key("probe", row["id"], probe["answer"], probe["context"])] == "pass")
    result["passed"] = int(
        not row["turn"]["error"]
        and result["missed_targets"] == 0
        and not any(result[k] for k in ("main_wrong", "background_wrong", "main_duplicates",
                                        "background_duplicates", "false_saves", "seed_errors",
                                        "attribute_errors", "check_failures"))
    )
    return dict(result)


def score(rows: list[dict], cases: dict[str, dict], reviews: dict[str, str]) -> dict:
    seen = Counter((row["id"], row["run"]) for row in rows)
    if any(count > 1 for count in seen.values()):
        raise ValueError("duplicate runs")
    totals: Counter = Counter()
    by_case: dict[str, Counter] = defaultdict(Counter)
    failures: dict[str, list[str]] = {}
    for row in sorted(rows, key=lambda r: (r["id"], r["run"])):
        result = score_row(cases[row["id"]], row, reviews)
        totals.update({k: result.get(k, 0) for k in METRICS})
        by_case[row["id"]].update({"runs": 1, "passed": result["passed"]})
        problems = [k for k in METRICS if k not in ("passed", "targets", "main_hits", "background_fills",
                                                     "probes", "probe_passes") and result.get(k)]
        if result.get("probes") and not result.get("probe_passes"):
            problems.append("probe")
        if row["turn"]["error"]:
            problems.append("error")
        if problems:
            failures[f"{row['id']}#{row['run']}"] = problems
    meta = rows[0]["evaluation"] if rows else {}
    return {
        "rubric": RUBRIC, **meta, "runs_scored": len(rows),
        "metrics": {k: totals[k] for k in METRICS},
        "by_case": {k: f"{v['passed']}/{v['runs']}" for k, v in sorted(by_case.items())},
        "failures": failures,
    }


def compare(report: dict, base: dict) -> dict:
    for key in ("rubric", "cases_sha256", "model", "runs"):
        if report.get(key) != base.get(key):
            raise ValueError(f"Reports differ in {key}: {base.get(key)} vs {report.get(key)}")
    if report.get("src_dirty") or base.get("src_dirty") or report.get("subset") or base.get("subset"):
        raise ValueError("Compare complete runs on clean sources only")
    return {
        "metrics": {k: [base["metrics"][k], report["metrics"][k]] for k in METRICS},
        "cases": {k: [base["by_case"].get(k), v] for k, v in report["by_case"].items()
                  if base["by_case"].get(k) != v},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--file", type=Path, help="The blind case file the runs used")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--template", type=Path)
    mode.add_argument("--reviews", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.observations.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = {case["id"]: case for case in load_cases(args.file)}
    if args.template:
        with args.template.open("x", encoding="utf-8") as handle:
            json.dump(template(rows, cases), handle, ensure_ascii=False, indent=1)
        return
    review = json.loads(args.reviews.read_text(encoding="utf-8"))
    if review.get("rubric") != RUBRIC:
        raise SystemExit("Review was made for another rubric")
    reviews = {item["key"]: item["verdict"] for item in review["items"]}
    if missing := [key for key, verdict in reviews.items() if not verdict]:
        raise SystemExit(f"{len(missing)} items have no verdict")
    report = score(rows, cases, reviews)
    if args.compare:
        report["compare"] = compare(report, json.loads(args.compare.read_text(encoding="utf-8")))
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
