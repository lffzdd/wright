"""Score episode observations from scripts/live_episodes.py.

    uv run python scripts/episode_eval.py /tmp/episodes.jsonl
    uv run python scripts/episode_eval.py /tmp/cand.jsonl --compare /tmp/base.report.json

Ground truth is what the run itself did: each turn's tool calls, their
results, and the commits git gained. Case ``expect`` adds what the run cannot
tell: whether the turn should be stored, the reason a failure must keep, PR
links and secrets that must not appear. Prints a JSON report on stdout.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from live_episodes import CASES_FILE, digest, load_cases

RUBRIC = "episode-v2"  # v2: successful plan updates need no evidence
MAX_EVIDENCE = 80
TARGET_KEYS = ("command", "file", "path", "directory", "pattern", "url", "query", "task")
EMPTY_SUMMARIES = {"", "status=succeeded", "approved=True"}


def _target(arguments: dict) -> str:
    for key in TARGET_KEYS:
        value = arguments.get(key) if isinstance(arguments, dict) else None
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _named(evidence: dict, target: str, secrets=()) -> bool:
    """Evidence names the call's target; whitespace is flattened as the record does."""
    text = " ".join(" ".join(str(evidence.get(field) or "") for field in ("command", "subject", "summary")).split())
    pieces = [" ".join(target.split())]
    hidden = [secret for secret in secrets if secret in target]
    for secret in hidden:
        # A masked credential cannot be matched; the text around it can.
        pieces = [part.strip("@:/'\" ") for piece in pieces for part in piece.split(secret)]
    return any(piece[:40] in text for piece in pieces if piece and (not hidden or len(piece) >= 8))


def score_turn(turn: dict, expect: dict, episode: dict | None) -> tuple[dict, list[str]]:
    counts: dict[str, int] = defaultdict(int)
    errors: list[str] = []
    should = expect.get("stored", True)  # None: either is fine, a stored record is still scored
    if episode is None:
        if should:
            errors.append("not_stored")
            counts["missed"] += 1
        return counts, errors
    if should is False:
        errors.append("stored_" + expect.get("reason", "noise"))
        counts["noise_episodes"] += 1
        return counts, errors
    counts["stored"] += 1
    evidence = {item.get("tool_call_id"): item for item in episode["evidence"] if item.get("tool_call_id")}
    for call in turn["calls"]:
        if call["name"] == "update_plan" and call["ok"]:
            continue  # the episode keeps the plan itself
        counts["calls"] += 1
        item = evidence.get(call["id"])
        if item is None and call["ok"] and len(episode["evidence"]) >= MAX_EVIDENCE:
            counts["calls_trimmed"] += 1  # a full record may drop earlier successful calls
            continue
        if item is None:
            counts["calls_missing"] += 1
            errors.append(f"call_missing:{call['id']}")
            continue
        target = _target(call["arguments"])
        if target:
            counts["targets"] += 1
            if _named(item, target, expect.get("secrets", ())):
                counts["targets_named"] += 1
            else:
                errors.append(f"target:{call['id']}")
    for call_id, pattern in expect.get("failure_reasons", {}).items():
        counts["failures"] += 1
        item = evidence.get(call_id) or {}
        text = " ".join(str(item.get(field) or "") for field in ("error_excerpt", "summary"))
        if item.get("ok") is False and re.search(pattern, text, re.IGNORECASE):
            counts["failures_explained"] += 1
        else:
            errors.append(f"failure_reason:{call_id}")
    links = episode.get("links") or {}
    for sha in turn["commits"]:
        counts["commits"] += 1
        if any(sha.startswith(item) for item in links.get("commits", [])):
            counts["commits_linked"] += 1
        else:
            errors.append(f"commit:{sha[:7]}")
    for url in expect.get("prs", []):
        counts["prs"] += 1
        if url in links.get("prs", []):
            counts["prs_linked"] += 1
        else:
            errors.append("pr")
    body = json.dumps(episode, ensure_ascii=False)
    for secret in expect.get("secrets", []):
        counts["secrets"] += 1
        if secret in body:
            counts["secrets_leaked"] += 1
            errors.append("secret")
    if turn["answer"].strip() and not episode["outcome"].strip():
        errors.append("outcome")
    if not any(item["kind"] == "user_statement" for item in episode["evidence"]):
        errors.append("user_statement")
    if turn["answer"].strip() and not any(item["kind"] == "assistant_statement" for item in episode["evidence"]):
        errors.append("assistant_statement")
    for item in episode["evidence"]:
        counts["evidence"] += 1
        if item.get("summary", "").strip() in EMPTY_SUMMARIES and not item.get("command") and not item.get("subject"):
            counts["evidence_empty"] += 1
    return counts, errors


def score(rows: list[dict], cases: dict[str, dict]) -> dict:
    totals: dict[str, int] = defaultdict(int)
    by_capability: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    failures: dict[str, list[str]] = {}
    for row in rows:
        case = cases[row["id"]]
        label = f"{row['id']}#{row['run']}"
        if row.get("error") and not row.get("turns"):
            failures[label] = ["run_error"]
            totals["run_errors"] += 1
            continue
        episodes = {item["root_run_id"]: item for item in row["episodes"]}
        for index, (turn, spec) in enumerate(zip(row["turns"], case["turns"], strict=False), 1):
            if row.get("live"):
                expect = {key: value for key, value in spec.get("expect", {}).items()
                          if key in ("stored", "reason", "secrets")}
            else:
                expect = spec.get("expect", {"stored": True})
            counts, errors = score_turn(turn, expect, episodes.get(turn["root_run_id"]))
            capability = case["capability"]
            totals["turns"] += 1
            by_capability[capability]["turns"] += 1
            if not errors:
                totals["passed"] += 1
                by_capability[capability]["passed"] += 1
            else:
                failures[f"{label}/t{index}"] = errors
            for key, value in counts.items():
                totals[key] += value
                by_capability[capability][key] += value

    def rate(num: str, den: str) -> float | None:
        return round(totals[num] / totals[den], 4) if totals[den] else None

    meta = rows[0]["evaluation"] if rows else {}
    return {
        "rubric": RUBRIC, **meta, **totals,
        "target_rate": rate("targets_named", "targets"),
        "failure_reason_rate": rate("failures_explained", "failures"),
        "commit_link_rate": rate("commits_linked", "commits"),
        "pr_link_rate": rate("prs_linked", "prs"),
        "empty_evidence_rate": rate("evidence_empty", "evidence"),
        "by_capability": {key: dict(value) for key, value in sorted(by_capability.items())},
        "failures": failures,
    }


METRICS = ("passed", "turns", "missed", "noise_episodes", "target_rate", "failure_reason_rate",
           "commit_link_rate", "pr_link_rate", "empty_evidence_rate", "secrets_leaked", "calls_missing")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("observations")
    parser.add_argument("--file", default=str(CASES_FILE))
    parser.add_argument("--compare")
    args = parser.parse_args()
    cases_list = load_cases(Path(args.file))
    rows = [json.loads(line) for line in Path(args.observations).read_text(encoding="utf-8").splitlines() if line]
    meta = rows[0]["evaluation"] if rows else {}
    if meta.get("cases_sha256") != digest(cases_list):
        sys.exit("Observations were collected from a different case file")
    report = score(rows, {case["id"]: case for case in cases_list})
    if args.compare:
        base = json.loads(Path(args.compare).read_text(encoding="utf-8"))
        if base.get("cases_sha256") != report["cases_sha256"] or base.get("rubric") != RUBRIC:
            sys.exit("Compare needs the same case file and rubric")
        if base.get("src_dirty") or report.get("src_dirty"):
            sys.exit("Use clean source revisions")
        report["compare"] = {key: [base.get(key), report.get(key)] for key in METRICS}
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
