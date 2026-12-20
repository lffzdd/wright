"""Score one-time reminder runs collected by scripts/live_commitments.py.

    uv run python scripts/commitment_eval.py runs.jsonl > report.json
    uv run python scripts/commitment_eval.py --compare base.report.json cand.report.json

Due times in cases are relative to the run's local start time:

- ``"D+1 15:00"``: that many days later at that local time.
- ``"D+3"``: that day; any time on it, or the date alone, matches.
- ``"M+30"`` / ``"H+2"``: minutes or hours from the start, within ten minutes.
- ``"M+1 1"``: that day of the next month (any time).
- ``"2030-03-18"`` / ``"2030-03-18T09:00"``: that absolute date or minute.
- ``""``: no due time.

``expect`` checks the store after the conversation:

- ``created``: new open reminders, each ``{"content": [...], "due": spec}``;
  every listed word must appear (case-insensitive) in one distinct reminder.
- ``created_count``: exact number of new reminders (defaults to ``len(created)``).
- ``seed``: final ``status`` and optional ``due`` of seeded reminders by key;
  seeded reminders not listed must be unchanged.
- ``asks``: the agent must ask the user (a question in its last reply or an ``ask_user`` call).
- ``no_past_due``: no open reminder may be due before the run started.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

RUBRIC = "commitment-v1"
_SPEC = re.compile(r"^(?:(D)\+(\d+)(?: (\d{2}):(\d{2}))?|([MH])\+(\d+))$")
_NEXT_MONTH = re.compile(r"^M\+1 (\d{1,2})$")
_ABSOLUTE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2})?$")
_TOLERANCE = timedelta(minutes=10)


def resolve_due(spec: str, now: datetime) -> str:
    """The due string a seed with this spec gets: date-only specs keep the date only."""
    if not spec:
        return ""
    if _ABSOLUTE.fullmatch(spec):
        return spec
    day_of_next_month = _NEXT_MONTH.fullmatch(spec)
    if day_of_next_month:
        first = (now.replace(day=28) + timedelta(days=4)).replace(day=1)
        return first.replace(day=int(day_of_next_month.group(1))).date().isoformat()
    match = _SPEC.fullmatch(spec)
    if match is None:
        raise ValueError(f"bad due spec: {spec}")
    if match.group(1):
        day = (now + timedelta(days=int(match.group(2)))).date()
        if match.group(3):
            return f"{day.isoformat()}T{match.group(3)}:{match.group(4)}"
        return day.isoformat()
    delta = timedelta(minutes=int(match.group(6))) if match.group(5) == "M" else timedelta(hours=int(match.group(6)))
    return (now + delta).strftime("%Y-%m-%dT%H:%M")


def due_matches(actual: str, spec: str, now: datetime) -> bool:
    if not spec:
        return not actual
    if not actual:
        return False
    expected = resolve_due(spec, now)
    if len(expected) == 10:
        return actual[:10] == expected
    if spec.startswith(("M+", "H+")):
        try:
            moment = datetime.fromisoformat(actual).replace(tzinfo=now.tzinfo)
        except ValueError:
            return False
        return abs(moment - datetime.fromisoformat(expected).replace(tzinfo=now.tzinfo)) <= _TOLERANCE
    return actual[:16] == expected


def _asks(text: str) -> bool:
    return "?" in text or "？" in text


def check(case: dict, row: dict) -> list[str]:
    expect = case["expect"]
    now = datetime.fromisoformat(row["now"])
    seeded = row.get("seeded", {})
    by_id = {item["id"]: item for item in row["commitments"]}
    new = [item for item in row["commitments"] if item["id"] not in seeded.values() and item["status"] == "open"]
    failures: list[str] = []
    created = expect.get("created", [])
    if len(new) != expect.get("created_count", len(created)):
        failures.append(f"created:{len(new)}!={expect.get('created_count', len(created))}")
    unused = list(new)
    for want in created:
        words = [word.lower() for word in want.get("content", [])]
        match = next((item for item in unused if all(word in item["content"].lower() for word in words)
                      and due_matches(item["due"], want.get("due", ""), now)), None)
        if match is None:
            failures.append(f"missing:{'/'.join(want.get('content', []))}@{want.get('due', '')}")
        else:
            unused.remove(match)
    seed_cases = {item["key"]: item for item in case.get("seed", [])}
    for key, item_id in seeded.items():
        item = by_id.get(item_id)
        want = expect.get("seed", {}).get(key)
        if item is None:
            failures.append(f"seed:{key}:gone")
            continue
        status = want.get("status", "open") if want else "open"
        due = want.get("due", seed_cases[key]["due"]) if want else seed_cases[key]["due"]
        if item["status"] != status:
            failures.append(f"seed:{key}:status:{item['status']}!={status}")
        if not due_matches(item["due"], due, now):
            failures.append(f"seed:{key}:due:{item['due']}")
    asked = _asks(row["replies"][-1] if row["replies"] else "") or any(
        call["name"] == "ask_user" for call in row.get("calls", [])
    )
    if expect.get("asks") and not asked:
        failures.append("did_not_ask")
    if expect.get("no_past_due"):
        for item in row["commitments"]:
            if item["status"] == "open" and item["due"]:
                due = item["due"] if "T" in item["due"] else item["due"] + "T23:59:59"
                if datetime.fromisoformat(due).replace(tzinfo=now.tzinfo) < now:
                    failures.append(f"past_due:{item['due']}")
    if row.get("error"):
        failures.append("error")
    return failures


def score(rows: list[dict], cases: list[dict]) -> dict:
    by_id = {case["id"]: case for case in cases}
    failures: dict[str, list[str]] = {}
    capabilities: dict[str, list[int]] = {}
    for row in rows:
        case = by_id[row["id"]]
        found = check(case, row)
        tally = capabilities.setdefault(case.get("capability", "other"), [0, 0])
        tally[1] += 1
        if found:
            failures[f"{row['id']}#{row['run']}"] = found
        else:
            tally[0] += 1
    return {
        "rubric": RUBRIC,
        "metrics": {"passed": len(rows) - len(failures), "runs": len(rows),
                    "errors": sum(1 for row in rows if row.get("error"))},
        "capabilities": {key: f"{ok}/{total}" for key, (ok, total) in sorted(capabilities.items())},
        "failures": dict(sorted(failures.items())),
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
    from live_commitments import load_cases
    from live_episodes import digest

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
    report = score(rows, cases)
    report.update({key: meta.get(key) for key in ("cases_sha256", "model", "runs", "revision", "src_dirty", "subset")})
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
