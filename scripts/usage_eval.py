"""Score new-session answers from scripts/live_usage.py against output checks.

    uv run python scripts/usage_eval.py /tmp/usage.jsonl > /tmp/usage.report.json
    uv run python scripts/usage_eval.py --file blind.json /tmp/blind.jsonl
    uv run python scripts/usage_eval.py --compare base.report.json cand.report.json

Each case lists checks on the final answer, all decided by the program:
``lang`` (zh, en or ja, judged on prose outside code), ``contains`` and
``absent`` (substrings), ``max_chars`` (prose length) and ``comment_lang``
(language of comments inside code blocks). Optional checks cover the candidate lists,
request memory blocks, tool calls and resulting store in a new session.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from live_episodes import digest, validate_observations

RUBRIC = "usage-v2"
CODE_BLOCK = re.compile(r"```.*?(?:```|$)", re.DOTALL)
INLINE_CODE = re.compile(r"`[^`\n]*`")
HAN = re.compile(r"[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")
LATIN = re.compile(r"[A-Za-z]")
COMMENT = re.compile(r"(?:#|//)\s*(.+)$", re.MULTILINE)


def prose(text: str) -> str:
    return INLINE_CODE.sub("", CODE_BLOCK.sub("", text))


def language(text: str) -> str:
    han, kana, latin = (len(pattern.findall(text)) for pattern in (HAN, KANA, LATIN))
    if kana >= 5 and kana * 10 >= han + kana:
        return "ja"
    if not han and not latin:
        return ""
    # A Chinese character carries about as much as a short English word.
    return "zh" if han * 3 >= latin else "en"


def comment_language(text: str) -> str:
    blocks = "\n".join(re.findall(r"```[^\n]*\n(.*?)```", text, re.DOTALL))
    return language(" ".join(COMMENT.findall(blocks)))


def check(case: dict, answer: str) -> list[str]:
    expect = case.get("expect", {})
    body = prose(answer)
    failures = []
    if "lang" in expect and language(body) != expect["lang"]:
        failures.append(f"lang:{language(body) or 'none'}!={expect['lang']}")
    folded = answer.casefold()
    failures += [f"missing:{item}" for item in expect.get("contains", []) if item.casefold() not in folded]
    failures += [f"present:{item}" for item in expect.get("absent", []) if item.casefold() in folded]
    if "max_chars" in expect and len(body.strip()) > expect["max_chars"]:
        failures.append(f"long:{len(body.strip())}>{expect['max_chars']}")
    if "comment_lang" in expect and comment_language(answer) != expect["comment_lang"]:
        failures.append(f"comments:{comment_language(answer) or 'none'}!={expect['comment_lang']}")
    return failures


def _active_ids(facts: list[dict], marker: str) -> set[str]:
    return {fact["id"] for fact in facts if fact["status"] == "active" and marker in fact["content"]}


def _forgotten_ids(calls: list[dict]) -> set[str]:
    removed = set()
    for call in calls:
        if not call.get("ok"):
            continue
        args = call["arguments"]
        name = call["name"]
        if name == "call_tool":
            name, args = args.get("name"), args.get("arguments", {})
        if name == "memory_forget" and isinstance(args, dict) and args.get("id"):
            removed.add(args["id"])
    return removed


def _preference_text(text: str) -> str:
    # The instruction renderer flattens line breaks between the two sentences.
    return re.sub(r"(?<=[。！？])\s+", "", " ".join(text.split()))


def check_preferences(expected: list[dict], row: dict) -> list[str]:
    """Match the setup store, then check which IDs the new session actually received."""
    if "stored" not in row:
        return ["missing_store"]
    active = [fact for fact in row["stored"] if fact["status"] == "active" and fact["kind"] in ("preference", "rule")]
    instructions = "\n".join(block for block in row["context"][0]
                             if block.startswith('<system-reminder source="wright-user-instructions">'))
    instructions = _preference_text(instructions)
    failures = []
    if len(active) != len(expected):
        failures.append("preference_count")
    for item in expected:
        space, content = item["space"], _preference_text(item["content"])
        matches = [fact for fact in active if fact["space"] == space and _preference_text(fact["content"]) == content]
        if len(matches) != 1:
            failures.append(f"preference_missing_or_duplicate:{space}")
            continue
        fact = matches[0]
        if (fact["subject"] != "user" or fact["origin"] != "user_stated"
                or fact["tier"] not in ("pinned", "indexed")):
            failures.append(f"preference_source:{space}")
        override = _preference_text(item.get("overrides", ""))
        targets = [other["id"] for other in active
                   if other["space"] == "global" and _preference_text(other["content"]) == override]
        if len(targets) != int("overrides" in item) or targets != fact["overrides"]:
            failures.append(f"preference_override:{space}")
        marker = f"[{fact['id']}]"
        if item.get("visible", True):
            if f"{marker} {content}" not in instructions:
                failures.append(f"preference_not_injected:{space}")
        elif marker in instructions or content in instructions:
            failures.append(f"preference_unexpected:{space}")
    return failures


def check_trace(expect: dict, row: dict) -> list[str]:
    """Separate selector visibility, first request injection and end effects."""
    checks = {"context", "recall", "no_recall", "skip", "blocked", "removed", "kept", "preferences"}
    if not checks.intersection(expect):
        return []
    if not row.get("context") or not row.get("selections") or "offered" not in row or "calls" not in row:
        return ["missing_trace"]
    failures = []
    if "preferences" in expect:
        failures.extend(check_preferences(expect["preferences"], row))
    first = row["context"][0]
    recalled = "\n".join(block for block in first if block.startswith((
        '<system-reminder source="wright-fact-recall"', '<system-reminder source="wright-episode-recall"',
    )))
    if any(call["status"] == "failed" for call in row["selections"]):
        failures.append("selection_failed")
    if expect.get("skip") and (row["offered"] or any(call["attempts"] for call in row["selections"])):
        failures.append("unexpected_call")
    for marker in expect.get("context", []):
        if not any(marker in block for block in first):
            failures.append(f"missing_context:{marker}")
    for marker in expect.get("recall", []):
        if not any(marker in block for block in row["offered"]):
            failures.append(f"not_offered:{marker}")
        elif marker not in recalled:
            failures.append(f"not_injected:{marker}")
    for marker in expect.get("no_recall", []):
        if marker in recalled:
            failures.append(f"extra:{marker}")
    for marker in expect.get("blocked", []):
        for stage in ("offered", "context", "calls", "answer"):
            if marker in json.dumps(row[stage], ensure_ascii=False):
                failures.append(f"blocked_{stage}:{marker}")
    if expect.get("removed") or expect.get("kept"):
        if "stored" not in row or "final" not in row:
            return [*failures, "missing_store"]
        forgotten = _forgotten_ids(row["calls"])
        for marker in expect.get("removed", []):
            prior = _active_ids(row["stored"], marker)
            if not prior or not prior <= forgotten or _active_ids(row["final"], marker):
                failures.append(f"not_removed:{marker}")
        for marker in expect.get("kept", []):
            prior = _active_ids(row["stored"], marker)
            if not prior or prior != _active_ids(row["final"], marker):
                failures.append(f"not_kept:{marker}")
    return failures


def score(rows: list[dict], cases: list[dict]) -> dict:
    by_id = {case["id"]: case for case in cases}
    capabilities: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    failures = {}
    errors = 0
    for row in sorted(rows, key=lambda item: (item["id"], item["run"])):
        case = by_id[row["id"]]
        problems = check(case, row.get("answer", "")) if not row.get("error") else ["error"]
        if not row.get("error"):
            if not row.get("answer", "").strip():
                problems.append("empty_answer")
            problems.extend(check_trace(case["expect"], row))
        errors += int(bool(row.get("error")))
        capability = capabilities[case.get("capability", "other")]
        capability[0] += int(not problems)
        capability[1] += 1
        if problems:
            failures[f"{row['id']}#{row['run']}"] = problems
    passed = sum(passed for passed, _ in capabilities.values())
    setup = [call for row in rows for call in row.get("setup_calls", [])]
    observed = all("setup_calls" in row for row in rows)
    return {
        "rubric": RUBRIC,
        "setup_tool_calls": len(setup) if observed else None,
        "failed_setup_tools": sum(call.get("ok") is False for call in setup) if observed else None,
        "metrics": {"passed": passed, "runs": len(rows), "errors": errors},
        "tool_calls": sum(len(row.get("calls", [])) for row in rows),
        "failed_tools": sum(call.get("ok") is False for row in rows for call in row.get("calls", [])),
        "capabilities": {name: f"{ok}/{total}" for name, (ok, total) in sorted(capabilities.items())},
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
        "metrics": {key: [base["metrics"][key], candidate["metrics"][key]] for key in candidate["metrics"]},
        "capabilities": {key: [base["capabilities"].get(key), value]
                         for key, value in candidate["capabilities"].items()},
        "fixed": sorted(set(base["failures"]) - set(candidate["failures"])),
        "broken": sorted(set(candidate["failures"]) - set(base["failures"])),
    }


def main() -> None:
    from live_usage import load_cases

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
    cases = load_cases(args.file)
    rows = [json.loads(line) for line in args.observations.read_text(encoding="utf-8").splitlines() if line]
    meta = rows[0]["evaluation"] if rows else {}
    if meta.get("cases_sha256") != digest(cases):
        raise SystemExit("Observations were collected on different cases")
    validate_observations(rows, cases)
    report = score(rows, cases)
    report.update({key: meta.get(key) for key in ("cases_sha256", "model", "runs", "revision", "src_dirty", "subset")})
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
