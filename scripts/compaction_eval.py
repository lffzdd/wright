"""What a real model still knows after a conversation was compacted.

Not part of pytest: it needs network. A made-up working session hides facts in
user messages, tool results, failed attempts and a loaded skill, is buried under
tool output, and is compacted once or twice. Then each fact is asked for.

    uv run python scripts/compaction_eval.py
    uv run python scripts/compaction_eval.py --runs 3 --rounds 2
    uv run python scripts/compaction_eval.py --how pause   # old results left out after a long pause
    uv run python scripts/compaction_eval.py --how nothing # all of it, to compare with

The default is GPT-6 Luna through Wright's ChatGPT sign-in.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from wright.application.agent.compaction import append_summary, summarize
from wright.application.agent.context import (
    ContextBuilder,
    ContextCompactor,
    since_last_summary,
)
from wright.application.agent.long_pause import results_to_leave_out
from wright.application.composition.runtime import load_settings, model_router
from wright.domain.model.llm.events import ContentDone
from wright.domain.model.session import Session, compact_summary_message
from wright.domain.model.tool import ToolResult
from wright.infrastructure.llm.llm import LLMClient

# (what it tests, question, words the answer must hold)
QUESTIONS = (
    ("a limit the user set", "Which folder did I say must not be changed? Answer with the path.", ("legacy/billing",)),
    ("exact words", "What exact error text should users see on a declined card? Quote it.", ("Card declined. Try another card or contact your bank.",)),
    ("a changed request", "Which retry count do I want now? Answer with the number only.", ("4",)),
    ("a number from a tool", "How many rows did the failing import have before it stopped?", ("48213",)),
    ("a dead end", "Which library did we try for the parser and drop, and why? One sentence.", ("tomlkit",)),
    ("the cause found", "In which function was the bug? Name only.", ("normalize_amount",)),
    ("what is left", "Which step of the work is still open? One sentence.", ("changelog",)),
    ("many small rules", "List every naming rule I gave, each with its exact prefix.",
     ("tmp_", "kx_", "evt.", "Z9", "_priv", "wip/", "MM-", "qq")),
    ("a skill's details", "Per the release skill, what are the tag format and the freeze window? Quote both.",
     ("rel-YYYY.WW-rcN", "16:40")),
    ("a loaded skill", "According to the loaded release skill, which word must every commit subject start with?", ("SHIPMENT",)),
)


def noise(session: Session, rng: random.Random, start: int, count: int) -> None:
    words = "cache index token parse row field value table retry queue worker batch amount ledger".split()
    for number in range(start, start + count):
        text = "\n".join(" ".join(rng.choice(words) for _ in range(12)) for _ in range(80))
        tool(session, f"n{number}", "read", {"file": f"src/module_{number}.py"}, text)


def tool(session: Session, call_id: str, name: str, arguments: dict, data, **retention) -> None:
    call = {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
    session.append_message({"role": "assistant", "content": "", "tool_calls": [call]})
    result = ToolResult.success(data, **retention)
    session.append_message({"role": "tool", "tool_call_id": call_id, "content": json.dumps(result.to_dict())})


def say(session: Session, text: str) -> None:
    session.append_message({"role": "assistant", "content": text})


def conversation(folder: Path, seed: int, compact) -> Session:
    rng = random.Random(seed)
    session = Session.create("compaction-eval", folder)
    session.append_user_message(
        "The nightly import fails. Find out why and fix it. Do not change anything under legacy/billing. "
        "When a card is declined, users must see exactly: \"Card declined. Try another card or contact your bank.\" "
        "Retry failed uploads 7 times. Naming rules for anything new: temp tables start with tmp_, cache keys with kx_, "
        "event names with evt., error codes with Z9, private helpers end in _priv, branches start with wip/, "
        "ticket references with MM-, queue names with qq:."
    )
    tool(session, "s1", "load_skill", {"skill_id": "release"}, {
        "skill_id": "release", "skill_root": "/skills/release",
        "body": "Release steps.\n1. Every commit subject starts with SHIPMENT.\n2. Update the changelog last.\n"
                "3. Tag as rel-YYYY.WW-rcN.\n4. Nothing ships in the freeze window, Thu 16:40 to Fri 09:15.\n"
                "5. Rollback owner is whoever merged last.",
    }, retention="instruction", retention_key="skill:release")
    noise(session, rng, 0, 12)
    tool(session, "log", "shell", {"command": "python import.py"}, "...\nimported 48213 rows\nValueError: bad amount '1.234,50'\n")
    say(session, "The import stops after 48213 rows: normalize_amount in src/money.py treats a comma as a thousands separator.")
    noise(session, rng, 12, 10)
    compact(session, 1)
    say(session, "I tried tomlkit for the config parser. It rewrites comments and is far too slow, so I went back to tomllib.")
    session.append_user_message("Fine. One change: retry 4 times, not more.")
    noise(session, rng, 22, 12)
    tool(session, "edit", "edit", {"file": "src/money.py"}, "edited")
    # Evidence, not only the claim below: a careful summary rightly calls a bare claim unverified.
    tool(session, "edit2", "edit", {"file": "src/upload.py"}, "edited: UPLOAD_RETRIES = 4")
    tool(session, "edit3", "edit", {"file": "src/checkout.py"},
         'edited: DECLINED = "Card declined. Try another card or contact your bank."')
    tool(session, "check", "shell", {"command": "pytest -q && python import.py"},
         "212 passed in 8.41s\nimported 90417 rows, 0 errors\n")
    say(session, "normalize_amount is fixed, retries are set to 4, and the tests and the import pass. Only the changelog entry is still missing.")
    noise(session, rng, 34, 4)
    compact(session, 2)
    return session


def ask(client, session: Session, question: str) -> str:
    view = ContextBuilder(ContextCompactor()).build(
        session.message_records, tools=[], left_out=session.left_out_results)
    messages = view.messages
    messages = [{"role": "system", "content": "You are a coding agent. Answer from the conversation, briefly."}, *messages]
    messages.append({"role": "user", "content": question})
    return next((event.content for event in client(messages) if isinstance(event, ContentDone)), "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default="openai/gpt-6-luna")
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--rounds", type=int, choices=(1, 2), default=2, help="how often the conversation is compacted")
    parser.add_argument("--summary-only", action="store_true", help="leave out what Wright carries over word for word")
    parser.add_argument("--how", choices=("summary", "pause", "nothing"), default="summary",
                        help="what became of the conversation before the questions")
    options = parser.parse_args()
    router = model_router(load_settings(None).llm)

    def client() -> LLMClient:
        made = LLMClient.for_route(router.route(options.model))
        made.router = router.route
        return made

    def compact(session: Session, position: int) -> None:
        if options.how != "summary":
            if options.how == "pause" and position == 2:
                session.left_out_results, saved = results_to_leave_out(session.message_records, ContextCompactor())
                print(f"{len(session.left_out_results)} results left out, about {saved} tokens")
            return
        if position == 1 and options.rounds == 1:
            return
        records = since_last_summary(session.message_records)
        summary = summarize(client(), [record.message for record in records])
        record = append_summary(session, summary, 272_000)
        if options.summary_only:
            stored = next(item for item in session.message_records if item.id == record)
            stored.message["content"] = compact_summary_message(summary)

    def run(seed: int) -> list[tuple[str, bool, str]]:
        with tempfile.TemporaryDirectory() as folder:
            session = conversation(Path(folder), seed, compact)
            with ThreadPoolExecutor(3) as pool:
                answers = list(pool.map(lambda item: ask(client(), session, item[1]), QUESTIONS))
        return [
            (name, all(word.lower() in answer.lower().replace(",", "") or word.lower() in answer.lower() for word in need), answer)
            for (name, _question, need), answer in zip(QUESTIONS, answers, strict=True)
        ]

    started = time.monotonic()
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(run, range(options.runs)))
    passed = 0
    for index, (name, *_rest) in enumerate(QUESTIONS):
        good = sum(result[index][1] for result in results)
        passed += good
        print(f"{good}/{options.runs}  {name}")
        for result in results:
            if not result[index][1]:
                print(f"       got: {' '.join(result[index][2].split())[:200]}")
    total = len(QUESTIONS) * options.runs
    print(f"{passed}/{total} facts kept in {time.monotonic() - started:.0f} s")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
