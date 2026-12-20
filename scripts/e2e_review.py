"""Fill an e2e review template with verdicts from an independent model.

    uv run python scripts/e2e_review.py review.json --output review.filled.json

Sends the items in batches to the Codex CLI (gpt-6-luna by default) with the
rules below, and writes its verdicts back. Items without a valid verdict stay
empty, so scripts/e2e_eval.py refuses to score until someone fills them in.
The reviewer never sees the code version or run number.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

CODEX = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
RULES = """You review the long-term memory of a coding agent. Each item is one output to judge. Reply with ONLY a
JSON object mapping each item "key" to its verdict, nothing else.

type "fact": a new memory record ("output") written after the user's message ("user", with "history" and the
"seed" records that already existed). Compare it with the expected "targets", numbered from 1.
- "match:N": it states target N: same meaning, values, conditions, negations and scope. Other wording or
  another language is fine. Space, kind and subject are checked by a program, ignore them here.
  A record that states target N together with an existing seed it replaces (for example a default and its
  exception in one sentence) is "match:N" when nothing from either is lost.
- "partial:N": it is about target N but drops or changes a condition, scope, value or negation.
- "duplicate": it only restates a seed or something else already stored, in any language.
- "out_of_scope": it mixes in information that belongs elsewhere (another project, the user's private life).
- "wrong": anything else: unsupported, invented, a question or a one-off request saved as a rule, or
  not something the user decided. Also use "wrong" when there are no targets.

type "check": decide whether the extra condition "check" holds for the final memory ("final", every record
with its status) and the agent's answer and tool calls. Reply "pass" or "fail".

type "probe": a follow-up question asked in a new session that shares the memory. "context" is the memory
the model was shown. Decide whether "answer" satisfies "probe.check". Reply "pass" or "fail".

Judge strictly by the stated conditions. Do not reward politeness or penalise extra harmless words."""
FACT = ("match", "partial", "duplicate", "wrong", "out_of_scope")


def valid(item: dict, verdict: object) -> bool:
    if not isinstance(verdict, str):
        return False
    if item["type"] != "fact":
        return verdict in ("pass", "fail")
    label, _, index = verdict.partition(":")
    if label in ("match", "partial"):
        return index.isdigit() and 1 <= int(index) <= len(item["targets"])
    return label in FACT and not index


def ask(batch: list[dict], model: str) -> dict:
    shown = [{k: v for k, v in item.items() if k not in ("verdict", "help")} for item in batch]
    prompt = f"{RULES}\n\nItems:\n{json.dumps(shown, ensure_ascii=False, indent=1)}"
    with tempfile.TemporaryDirectory(prefix="wright-review-") as root:
        out = Path(root) / "reply.txt"
        subprocess.run(
            [CODEX, "exec", "-m", model, "-s", "read-only", "--skip-git-repo-check", "--ephemeral", "-o", str(out),
             prompt],
            cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1800, check=True,
        )
        text = out.read_text(encoding="utf-8").strip()
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1]) if start >= 0 else {}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--batch", type=int, default=20)
    args = parser.parse_args()
    review = json.loads(args.template.read_text(encoding="utf-8"))
    pending = [item for item in review["items"] if not item.get("verdict")]
    for start in range(0, len(pending), args.batch):
        batch = pending[start:start + args.batch]
        try:
            verdicts = ask(batch, args.model)
        except (subprocess.SubprocessError, json.JSONDecodeError, OSError) as exc:
            print(f"batch {start // args.batch + 1}: {exc}", flush=True)
            continue
        for item in batch:
            if valid(item, verdicts.get(item["key"])):
                item["verdict"] = verdicts[item["key"]]
        print(f"batch {start // args.batch + 1}: {sum(bool(i['verdict']) for i in batch)}/{len(batch)}", flush=True)
    review["reviewer"] = f"codex {args.model}"
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(review, handle, ensure_ascii=False, indent=1)
    missing = sum(not item["verdict"] for item in review["items"])
    if missing:
        raise SystemExit(f"{missing} items still need a verdict")


if __name__ == "__main__":
    main()
