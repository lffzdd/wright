"""Does what was learned from one piece of work help the next one?

    uv run python scripts/live_lessons.py --live --model openai/gpt-6-luna --runs 3 --output /tmp/lessons.jsonl
    uv run python scripts/live_lessons.py --report /tmp/lessons.jsonl

Each case does a first piece of work, then a second one in a new session of the
same project with its files put back. The second is done three times, from the
same first one: with no memory of it (``none``), with the episode as recorded
(``episode``) and with the lessons drawn from it (``lesson``). Only that
differs, so the difference in steps and failures is what the lessons are worth.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests" / "memory" / "lesson_cases.json"
# Unrelated earlier work of the same project, so that the right episode has to be found.
HISTORY = ROOT / "tests" / "memory" / "lesson_history.json"
ARMS = ("none", "episode", "lesson")
sys.path.insert(0, str(ROOT / "scripts"))

from live_e2e import _calls, _observe_context, _revision, _runtime  # noqa: E402
from live_episodes import SignIn, digest  # noqa: E402


class Allow:
    """The work happens in a throwaway folder, inside Wright's own sandbox."""

    def prompt_permission(self, permission_prompt):
        return "allow_once"

    def prompt_user(self, question, context="", options=()):
        return None


def load_cases(path: Path) -> list[dict]:
    cases = json.loads(path.read_text(encoding="utf-8"))
    files = {case["id"]: case.get("files") for case in cases}
    return [{**case, "files": case.get("files") or files[case["same_files_as"]]} for case in cases]


def _put_files(workspace: Path, files: dict[str, str]) -> None:
    if workspace.exists():
        shutil.rmtree(workspace)
    for name, content in files.items():
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def _passed(workspace: Path, check: dict, calls: list[dict]) -> bool:
    def holds(name: str, text: str) -> bool:
        path = workspace / name
        return path.is_file() and text in path.read_text(encoding="utf-8")

    command = check.get("called", "")
    return (
        all(holds(name, text) for name, text in check.get("contains", {}).items())
        and not any(holds(name, text) for name, text in check.get("absent", {}).items())
        and all(
            any(text in path.read_text(encoding="utf-8") for path in workspace.glob(pattern))
            for pattern, text in check.get("any", {}).items()
        )
        # The check itself uses up the prepared state, so it is not run again here.
        and (not command or any(call["ok"] and command in str(call["arguments"].get("command")) for call in calls))
    )


def _work(workspace: Path, model: str, turns: list[str], *, learn: bool) -> dict:
    from wright.application.composition.runtime import shutdown_runtime

    runtime = _runtime(workspace, model, prompter=Allow())
    try:
        manager, session = runtime.agent.memory, runtime.session_state
        if not manager.directory.is_relative_to(Path.cwd()):
            raise RuntimeError("Memory directory outside isolated workspace")
        manager.auto_extract = learn
        requests: list = []
        started = time.monotonic()
        with _observe_context(runtime, requests):
            answers = [runtime.agent.run(text, max_steps=30) or "" for text in turns]
        seconds = round(time.monotonic() - started, 1)
        manager.flush_extraction(session)
        calls = _calls(session)
        return {
            "answers": answers, "calls": calls, "seconds": seconds,
            "failed_calls": sum(call["ok"] is False for call in calls),
            "tokens": sum(turn.usage.total_tokens for turn in session.turns if turn.usage is not None),
            "recalled": [text for text in (requests[0] if requests else []) if "episode-recall" in text],
            "lessons": [item.to_dict() for ep in manager.service.list_episodes() for item in ep.lessons],
            "lesson_calls": [item.to_dict() for item in manager.meter.lessons],
        }
    finally:
        shutdown_runtime(runtime)


def _prepare(workspace: Path, model: str, *, lessons: bool) -> None:
    from wright.application.composition.runtime import shutdown_runtime

    runtime = _runtime(workspace, model, prompter=Allow())
    try:
        store = runtime.agent.memory.service.store
        recorded = store.list_episodes()
        for number, item in enumerate(json.loads(HISTORY.read_text(encoding="utf-8"))):
            store.save_episode(replace(
                recorded[0], id=f"ep-old-{number}", session_id=f"old-{number}", root_run_id=f"old-{number}",
                lessons=(), evidence=(), tools=(), links={}, **item,
            ))
        for episode in recorded if not lessons else ():
            store.replace_episode(replace(episode, lessons=()))
    finally:
        shutdown_runtime(runtime)


def run_case(case: dict, model: str) -> dict:
    # Only the memory is put back between arms. The home also links to the
    # machine's toolchains, which must not be copied.
    workspace, memory, kept = Path.cwd() / "project", Path.cwd() / "home" / "memory", Path.cwd() / "kept"
    _put_files(workspace, case["files"])
    first = _work(workspace, model, case["first"], learn=True)
    shutil.copytree(memory, kept, symlinks=True)
    result = {"id": case["id"], "first": first, "arms": {}}
    for arm in ARMS:
        _put_files(workspace, case["files"])
        shutil.rmtree(memory)
        if arm != "none":
            shutil.copytree(kept, memory, symlinks=True)
            _prepare(workspace, model, lessons=arm == "lesson")
        row = _work(workspace, model, [case["then"]], learn=False)
        result["arms"][arm] = {**row, "passed": _passed(workspace, case["check"], row["calls"])}
    return result


def isolated(case: dict, model: str, sign_in: SignIn) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-lessons-") as root:
        root = str(Path(root).resolve())
        sign_in.copy_to(Path(root) / "home")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WRIGHT_", "OPENAI_", "DEEPSEEK_"))}
        env.update(WRIGHT_HOME=str(Path(root) / "home"), WRIGHT_AUTO_TITLE="0", WRIGHT_PERMISSION_INTERACTIVE="1")
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", "--model", model],
                              input=json.dumps(case), cwd=root, env=env, capture_output=True, text=True, timeout=1500)
        if proc.returncode:
            raise RuntimeError(proc.stderr[-800:])
        return json.loads(proc.stdout.splitlines()[-1])


def report(path: Path, cases: list[dict]) -> None:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    unrelated = {case["id"] for case in cases if case.get("unrelated")}
    groups = defaultdict(list)
    for row in rows:
        groups[row["id"]].append(row)
    print(f"{'case':6}{'arm':10}{'passed':>8}{'calls':>8}{'failed':>8}{'tokens':>10}{'seconds':>9}  recalled")
    for name, group in [*sorted(groups.items()), ("all", [row for row in rows if row["id"] not in unrelated])]:
        for arm in ARMS if group else ():
            arms = [row["arms"][arm] for row in group]
            print(f"{name:6}{arm:10}{sum(a['passed'] for a in arms):>5}/{len(arms)}"
                  f"{mean(len(a['calls']) for a in arms):>8.1f}{mean(a['failed_calls'] for a in arms):>8.1f}"
                  f"{mean(a['tokens'] for a in arms):>10.0f}{mean(a['seconds'] for a in arms):>9.1f}"
                  f"  {sum(bool(a['recalled']) for a in arms)}/{len(arms)}")
        if name != "all":
            print(f"{'':6}lessons written: {[len(row['first']['lessons']) for row in group]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--live", action="store_true", help="Required: every case calls a real model")
    parser.add_argument("--model", default="openai/gpt-6-luna")
    parser.add_argument("--file", type=Path, default=CASES)
    parser.add_argument("--cases", default="")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.worker:
        if Path(os.environ.get("WRIGHT_HOME", "")).resolve() != Path.cwd().resolve() / "home":
            parser.error("Worker requires an isolated home")
        print(json.dumps(run_case(json.loads(sys.stdin.read()), args.model), ensure_ascii=False))
        return
    cases = load_cases(args.file)
    if args.report:
        report(args.report, cases)
        return
    if not args.live or not args.output:
        parser.error("Pass --live and --output")
    revision, dirty = _revision()
    meta = {"cases_sha256": digest(cases), "model": args.model, "revision": revision, "src_dirty": dirty}
    wanted = set(args.cases.split(",")) if args.cases else {case["id"] for case in cases}
    jobs = [(case, run) for case in cases if case["id"] in wanted for run in range(1, args.runs + 1)]
    sign_in, failed = SignIn(), []
    with args.output.open("x", encoding="utf-8") as output, ThreadPoolExecutor(args.jobs) as pool:
        futures = {pool.submit(isolated, case, args.model, sign_in): f"{case['id']}#{run}" for case, run in jobs}
        for future in as_completed(futures):
            try:
                row = future.result()
            except Exception as exc:
                failed.append(futures[future])
                print(failed[-1], "ERROR", exc, flush=True)
                continue
            print(json.dumps({**row, "evaluation": meta}, ensure_ascii=False), file=output, flush=True)
            print(futures[future], "ok", flush=True)
    report(args.output, cases)
    if failed:
        raise SystemExit(f"Failed cases: {','.join(failed)}")


if __name__ == "__main__":
    main()
