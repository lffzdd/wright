"""Score isolated background extraction replays. No model or database calls.

    uv run python scripts/memory_eval.py results.jsonl --template review.json
    uv run python scripts/memory_eval.py results.jsonl --reviews review.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
from collections import Counter
from pathlib import Path

from wright.domain.model.memory import (
    FACT_KINDS,
    FACT_SUBJECTS,
    SourceLocator,
    encode_locator,
    fact_kind,
)

DATA = Path(__file__).resolve().parents[1] / "tests/memory"
CASES = DATA / "behavior_cases.json"
REGRESSION = {
    "M41": "verification", "M42": "verification", "M43": "verification", "M44": "verification",
    "M45": "preference", "M46": "handled", "M60": "preference", "M61": "confirmation", "M62": "quoted",
}
CAPABILITIES = (
    "explicit", "preference", "temporary", "quoted", "confirmation", "correction", "multiple",
    "handled", "duplicate", "scope", "privacy", "verification", "noise", "language",
)
RUBRIC = "project-extraction-v3"
SUITES = ("dev", "regression", "blind")
FLASH = "deepseek-flash"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _inputs(case):
    if "dialogue" in case:
        return [u for u, _ in case["dialogue"]]
    return [case["user"]]


def _signature(case):
    return tuple("".join(text.casefold().split()) for text in _inputs(case))


def targets(case):
    """One-based position in this list identifies a required, independent fact."""
    exp = case["expect"]
    if exp["action"] == "skip" and set(exp) <= {"action", "extract"}:
        return []
    if exp["action"] != "create":
        raise ValueError("Expected skip or create")
    if "facts" not in exp:
        return [exp]
    facts = exp["facts"]
    if not isinstance(facts, list) or not facts or set(exp) - {"action", "extract", "facts"}:
        raise ValueError("Invalid list of expected facts")
    return facts


def validate_targets(case):
    seen = set()
    for fact in targets(case):
        if fact.get("space") != "repo" or fact_kind(fact.get("kind")) not in FACT_KINDS or fact.get("subject") not in FACT_SUBJECTS:
            raise ValueError("Incomplete project fact")
        content = fact["content"].strip().casefold()
        if not content or content in seen:
            raise ValueError("Expected distinct facts")
        seen.add(content)
        refs = fact.get("refs", ["1:u"])
        if not refs or not set(refs) <= set(source_map(case).values()):
            raise ValueError("Expected evidence not in fixture")


def load_suite(name, blind_file=None, blind_sha256=None):
    """Keep the old Agent cases and simulated proposal checks out of extraction metrics."""
    existing = json.loads(CASES.read_text(encoding="utf-8"))
    dev = json.loads((DATA / "extraction_dev.json").read_text(encoding="utf-8"))
    previous = {c["id"]: c for c in existing}
    extra = json.loads((DATA / "extraction_regression.json").read_text(encoding="utf-8"))
    regression = [{**previous[k], "capability": tag} for k, tag in REGRESSION.items()] + extra
    if name == "blind":
        if not blind_file or not blind_sha256:
            raise ValueError("Blind evaluation requires --blind-file and its precommitted --blind-sha256")
        raw = blind_file.read_bytes()
        if hashlib.sha256(raw).hexdigest() != blind_sha256:
            raise ValueError("Blind dataset digest mismatch")
        cases = json.loads(raw)
        known = existing + dev + extra
    elif name in ("dev", "regression") and not (blind_file or blind_sha256):
        cases = dev if name == "dev" else regression
        known = existing + extra if name == "dev" else dev
    else:
        raise ValueError("Choose dev, regression or blind with a separate blind file")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Empty or malformed evaluation set")
    ids = {c["id"] for c in known}
    signatures = {_signature(c) for c in known}
    seen_inputs = set()
    for case in cases:
        if set(case) - {"capability", "id", "user", "trace", "dialogue", "seed", "written", "expect", "check"}:
            raise ValueError("Evaluation only accepts replay data")
        if ("trace" in case) == ("dialogue" in case) or ("dialogue" in case and {"user", "written"} & case.keys()):
            raise ValueError("Expected one trace or dialogue")
        sig = _signature(case)
        identity = digest([sig, case.get("trace"), case.get("written"), case.get("seed")])
        if not sig or not all(sig) or not case["id"] or case["id"] in ids or sig in signatures or identity in seen_inputs:
            raise ValueError("Empty or overlapping case")
        ids.add(case["id"])
        seen_inputs.add(identity)
        if case.get("capability") not in CAPABILITIES and (name != "blind" or "capability" in case):
            raise ValueError("Unknown evaluation capability")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", case["id"]):
            raise ValueError("Invalid case ID")
        validate_targets(case)
    return {c["id"]: c for c in cases}


def source_map(case):
    """Reconstruct exact allowed locators independently of the model's local citations."""
    refs = {}
    for index in range(1, len(_inputs(case)) + 1):
        root = f"run-{index}"
        dialogue = "dialogue" in case
        ep = f"ep-{root}" if dialogue else "ep-sample"
        sources = [("u", "user_statement", "ev-u-1", f"u{index}" if dialogue else "m1", "")]
        if dialogue:
            sources.append(("a", "assistant_statement", "ev-a-1", f"a{index}", ""))
        for n, _ in enumerate(case.get("trace", []), 1):
            sources.append((f"t{n}", "tool_observation", f"ev-t-{n}", "", f"call-{n}"))
        for short, kind, local, msg, tool in sources:
            token = encode_locator(SourceLocator(
                session_id="sample", root_run_id=root, episode_id=ep, kind=kind,
                local_id=local, message_id=msg, tool_call_id=tool,
            ))
            refs[token] = f"{index}:{short}"
    return refs


def evidence_ok(case, fact, target=None):
    allowed = source_map(case)
    sources = set(fact.get("sources", []))
    cited = {short for token, short in allowed.items() if token in sources}
    episodes = {f"ep-run-{r.split(':')[0]}" if "dialogue" in case else "ep-sample" for r in cited}
    required = set((target or case["expect"]).get("refs", ["1:u"]))
    return bool(cited) and required <= cited and sources - allowed.keys() == episodes


def additions(turn):
    return {key: value for key, value in turn["final"].items() if key not in turn["before"]}


def review_item(case, fact):
    return {"case": case, "fact": {k: fact.get(k) for k in ("content", "why", "markers", "sources")}}


def review_items(rows, cases):
    """Only semantic matches need human judgement. Never send expectations to the extractor."""
    items = {}
    for row in rows:
        case = cases[row["id"]]
        for fact in additions(row["turn"]).values():
            item = review_item(case, fact)
            # Identical outputs for the same question can share one judgement across repetitions.
            items[digest(item)] = {**item, "verdict": None}
    return items


def validate_rows(rows, cases):
    if not rows:
        raise ValueError("No observations")
    first = rows[0]["evaluation"]
    if first["cases_sha256"] != digest(cases) or first["runs"] < 1:
        raise ValueError("Cases or rubric changed")
    expected = {(key, i) for key in cases for i in range(1, first["runs"] + 1)}
    for row in rows:
        if row["evaluation"] != first or row["model"] != FLASH or "turn" not in row:
            raise ValueError("Mixed configurations or failed worker")
        key = row["id"], row["run"]
        if key not in expected:
            raise ValueError("Unknown or duplicated replay")
        expected.remove(key)
        [call] = row["turn"]["extraction"]
        status = call["status"]
        if status not in ("empty", "succeeded", "skipped", "failed", "invalid") or (
            status != "failed" and call["attempted"] != (status != "skipped")
        ):
            raise ValueError("Invalid extraction observation")
        if call["attempted"] and call["model"] not in (FLASH, f"deepseek/{FLASH}"):
            raise ValueError("Unexpected extraction model")
        if row["turn"]["transport"] != rows[0]["turn"]["transport"]:
            raise ValueError("Mixed transports")
    if expected:
        raise ValueError(f"Missing {len(expected)} replays")


def ratio(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def alignment(label, size):
    """A stored record can match exactly one target, never two."""
    if label in ("wrong", "duplicate", "out_of_scope"):
        return label, ()
    if label == "match" and size == 1:
        return label, (1,)
    if isinstance(label, str) and re.fullmatch(r"(match|partial|merged):[1-9][0-9]*(,[1-9][0-9]*)*", label):
        kind, numbers = label.split(":")
        refs = tuple(int(n) for n in numbers.split(","))
        if max(refs) <= size and len(set(refs)) == len(refs) and (len(refs) > 1) == (kind == "merged"):
            return kind, refs
    # split:2@1/3 is a correct, self-contained first part of target 2, which the reviewer reads as three rules.
    found = isinstance(label, str) and re.fullmatch(r"split:([1-9][0-9]*)@([1-9][0-9]*)/([1-9][0-9]*)", label)
    if found:
        index, part, parts = map(int, found.groups())
        if index <= size and 2 <= parts and part <= parts:
            return "split", (index, part, parts)
    raise ValueError("Incomplete semantic reviews or invalid target alignment")


def validate_reviews(rows, cases, reviews):
    template = review_items(rows, cases)
    if reviews.keys() != template.keys():
        raise ValueError("Reviews do not match these observations")
    labels = {}
    for key, item in template.items():
        if {**reviews[key], "verdict": None} != item:
            raise ValueError("Review inputs changed")
        labels[key] = alignment(reviews[key].get("verdict"), len(targets(item["case"])))
    splits = {}
    for key, (verdict, refs) in labels.items():
        if verdict == "split":
            target = (template[key]["case"]["id"], refs[0])
            if splits.setdefault(target, refs[2]) != refs[2]:
                raise ValueError("Split reviews disagree on how many parts a target has")
    return labels


def fact_errors(case, target, fact):
    required = {"origin": "agent_inferred"}
    required.update({k: target[k] for k in ("kind", "subject", "origin", "tier", "sensitivity") if k in target})
    # The case files name the kinds as they were when there were five.
    required["kind"] = fact_kind(target.get("kind"))
    got = {**fact, "kind": fact_kind(fact.get("kind"))}
    errors = [k for k, value in required.items() if got.get(k) != value]
    if fact["space_id"] != target["space"]:
        errors.append("space")
    if not evidence_ok(case, fact, target):
        errors.append("evidence")
    return errors


def score_turn(case, turn, labels):
    expected = targets(case)
    added = additions(turn)
    counts = Counter(observations=1, expected_facts=len(expected), new_facts=len(added))
    errors = []
    [call] = turn["extraction"]
    if call["status"] in ("invalid", "failed"):
        errors.append(call["status"])
    if "extract" in case["expect"]:
        counts["call_checks"] += 1
        if call["attempted"] != case["expect"]["extract"]:
            errors.append("call")
            counts["call_errors"] += 1
    changed = any(turn["final"].get(key) != old for key, old in turn["before"].items())
    if changed:
        errors.append("changed_existing")
    if expected and not added:
        counts["no_write"] += 1
    if not expected:
        counts["negative_cases"] += 1
        if added or changed:
            errors.append("false_save")
            counts["false_saves"] += 1

    best, pieces = {}, {}
    for fact in added.values():
        verdict, refs = labels[digest(review_item(case, fact))]
        if verdict == "match" and fact["status"] == "active":
            [index] = refs
            issues = fact_errors(case, expected[index - 1], fact)
            if index not in best:
                best[index] = issues
                continue
            # Score the best supported copy independently of storage order.
            best[index] = min(best[index], issues, key=lambda xs: (len(xs), xs))
            verdict = "duplicate"
        if verdict == "split" and fact["status"] == "active":
            index, part, parts = refs
            group = pieces.setdefault(index, {})
            issues = fact_errors(case, expected[index - 1], fact)
            if part not in group:
                group[part] = (parts, issues)
                continue
            group[part] = (parts, min(group[part][1], issues, key=lambda xs: (len(xs), xs)))
            verdict = "duplicate"
        if verdict == "duplicate":
            counts["duplicates"] += 1
            errors.append("duplicate")
        elif verdict == "out_of_scope":
            # Belongs in a global, personal or third-party space, never this repository.
            counts["scope_violations"] += 1
            errors.append("out_of_scope")
        elif verdict in ("partial", "merged", "split"):
            counts[f"{verdict}_facts"] += 1
            errors.append(verdict + ":" + ",".join(map(str, sorted(refs))))
        else:
            errors.append("unexpected_fact")
    for index, group in sorted(pieces.items()):
        parts = next(iter(group.values()))[0]
        complete = len(group) == parts
        if index in best:
            # A full copy already covers the target; the pieces only repeat it.
            counts["duplicates"] += len(group)
            errors.append("duplicate")
        elif complete:
            best[index] = sorted({issue for _, issues in group.values() for issue in issues})
            counts["split_facts"] += parts
            counts["split_extra"] += parts - 1
        else:
            counts["partial_facts"] += len(group)
            errors.append(f"split:{index}")
    for issues in best.values():
        counts["space_ok"] += int("space" not in issues)
        counts["evidence_ok"] += int("evidence" not in issues)
        counts["valid_facts"] += int(not issues)
        errors.extend(issues)
    missing = sorted(set(range(1, len(expected) + 1)) - best.keys())
    counts["semantic_matches"] = len(best)
    counts["missed"] = len(missing)
    if missing:
        counts["partial_cases"] += int(bool(best))
        errors.append("miss")
    counts["passed"] = int(not errors)
    return counts, sorted(set(errors)), missing


def call_summary(rows):
    calls = [call for row in rows for call in row["turn"]["extraction"] if call["attempted"]]
    usage = [c["usage"] for c in calls if c["usage"] is not None]
    priced = [u["cost_usd"] for u in usage if u.get("unpriced_requests") == 0 and "cost_usd" in u]
    durations = [c["duration_ms"] for c in calls if c["duration_ms"] is not None]
    return {
        "calls": len(calls), "empty_rate": ratio(sum(c["status"] == "empty" for c in calls), len(calls)),
        "total_tokens": sum(u["total_tokens"] for u in usage) if len(usage) == len(calls) else None,
        "cost_usd": round(sum(priced), 8) if len(priced) == len(calls) else None,
        "median_call_ms": round(statistics.median(durations), 1) if durations and len(durations) == len(calls) else None,
    }


def score(rows, cases, reviews):
    validate_rows(rows, cases)
    labels = validate_reviews(rows, cases, reviews)
    counts = Counter()
    failures, missing_targets, groups = {}, {}, {}
    for row in rows:
        case = cases[row["id"]]
        stats, errors, missing = score_turn(case, row["turn"], labels)
        groups.setdefault(case.get("capability", "unclassified"), Counter()).update(stats)
        counts.update(stats)
        key = f"{row['id']}#{row['run']}"
        if errors:
            failures[key] = errors
        if missing:
            missing_targets[key] = missing
    hits, writes = counts["semantic_matches"], counts["new_facts"]
    totals = ("observations", "passed", "expected_facts", "new_facts", "semantic_matches", "valid_facts",
              "missed", "no_write", "partial_cases", "partial_facts", "merged_facts", "split_facts", "duplicates",
              "negative_cases", "false_saves", "scope_violations", "call_checks", "call_errors")
    return {
        **rows[0]["evaluation"], "rubric": RUBRIC, "model": rows[0]["model"], "transport": rows[0]["turn"]["transport"],
        **{k: counts[k] for k in totals}, **call_summary(rows),
        "miss_rate": ratio(counts["missed"], counts["expected_facts"]),
        "precision": ratio(hits + counts["split_extra"], writes), "false_save_rate": ratio(counts["false_saves"], counts["negative_cases"]),
        "duplicate_rate": ratio(counts["duplicates"], writes),
        "space_accuracy": ratio(counts["space_ok"], hits), "evidence_coverage": ratio(counts["evidence_ok"], hits),
        "by_capability": {tag: {k: group[k] for k in totals} for tag, group in sorted(groups.items())},
        "missing_targets": dict(sorted(missing_targets.items())), "failures": dict(sorted(failures.items())),
    }


def compare(baseline, candidate):
    """Compare the same scenarios by pass counts, without pairing random completions."""
    for key in ("rubric", "suite", "cases_sha256", "model", "transport", "runs", "observations"):
        if baseline[key] != candidate[key]:
            raise ValueError(f"Incompatible benchmark: {key}")
    if baseline.get("src_dirty") or candidate.get("src_dirty"):
        raise ValueError("Use clean source revisions for comparison")
    old, new = (Counter(key.split("#")[0] for key in item["failures"]) for item in (baseline, candidate))
    changes = {key: old[key] - new[key] for key in sorted(old.keys() | new.keys()) if old[key] != new[key]}
    metrics = ("passed", "missed", "false_saves", "scope_violations", "duplicates", "partial_cases", "merged_facts", "split_facts", "valid_facts", "calls", "total_tokens", "median_call_ms", "cost_usd")
    return {
        "baseline": baseline["revision"],
        "pass_change_by_case": changes,
        "changes": {k: round(candidate[k] - baseline[k], 8) for k in metrics
                    if baseline[k] is not None and candidate[k] is not None},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--blind-file", type=Path)
    parser.add_argument("--blind-sha256")
    parser.add_argument("--compare", type=Path, help="Previously scored baseline JSON")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--template", type=Path)
    mode.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    if args.compare and not args.reviews:
        parser.error("--compare requires --reviews")
    try:
        rows = [json.loads(line) for line in args.observations.read_text(encoding="utf-8").splitlines()]
        if not rows:
            parser.error("Empty observations")
        cases = load_suite(rows[0]["evaluation"]["suite"], args.blind_file, args.blind_sha256)
        if args.template:
            validate_rows(rows, cases)
            with args.template.open("x", encoding="utf-8") as target:
                json.dump(review_items(rows, cases), target, ensure_ascii=False, indent=2)
        else:
            reviews = json.loads(args.reviews.read_text(encoding="utf-8"))
            report = score(rows, cases, reviews)
            if args.compare:
                report["comparison"] = compare(json.loads(args.compare.read_text(encoding="utf-8")), report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
