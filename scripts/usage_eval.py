"""Score new-session answers from scripts/live_usage.py against output checks.

    uv run python scripts/usage_eval.py /tmp/usage.jsonl > /tmp/usage.report.json
    uv run python scripts/usage_eval.py --file blind.json /tmp/blind.jsonl
    uv run python scripts/usage_eval.py --compare base.report.json cand.report.json

Each case lists checks on the final answer, all decided by the program:
``lang`` (zh, en or ja, judged on prose outside code), ``contains`` and
``absent`` (substrings), ``max_chars`` (prose length) and ``comment_lang``
(language of comments inside code blocks). These checks measure the model's
output only; nothing here is a rule inside Wright.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from live_episodes import digest

RUBRIC = "usage-v1"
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


def score(rows: list[dict], cases: list[dict]) -> dict:
    by_id = {case["id"]: case for case in cases}
    capabilities: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    failures = {}
    errors = 0
    for row in sorted(rows, key=lambda item: (item["id"], item["run"])):
        case = by_id[row["id"]]
        problems = check(case, row.get("answer", "")) if not row.get("error") else ["error"]
        errors += int(bool(row.get("error")))
        capability = capabilities[case.get("capability", "other")]
        capability[0] += int(not problems)
        capability[1] += 1
        if problems:
            failures[f"{row['id']}#{row['run']}"] = problems
    passed = sum(passed for passed, _ in capabilities.values())
    return {
        "rubric": RUBRIC,
        "metrics": {"passed": passed, "runs": len(rows), "errors": errors},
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
    report = score(rows, cases)
    report.update({key: meta.get(key) for key in ("cases_sha256", "model", "runs", "revision", "src_dirty", "subset")})
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
