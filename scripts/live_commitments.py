"""Collect how the main agent creates and changes one-time reminders.

    uv run python scripts/live_commitments.py --live --model openai/gpt-6-luna --runs 3 --output /tmp/k.jsonl
    uv run python scripts/live_commitments.py --live --cases K01,K08 --output /tmp/sample.jsonl

Each case may seed open reminders (due times relative to the start of the
run), then sends its user lines to the agent in one session. It records the
local start time, the agent's replies, its tool calls and every commitment in
the store afterwards. Expectations stay in this process. Score with
scripts/commitment_eval.py.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests" / "memory" / "commitment_cases.json"
sys.path.insert(0, str(ROOT / "scripts"))

from commitment_eval import resolve_due  # noqa: E402
from live_e2e import _revision  # noqa: E402
from live_episodes import FLASH, SignIn, digest  # noqa: E402

HIDDEN = ("expect", "capability", "note")


class Prompter:
    """Memory and reminder tools are approved; other tools and questions to the user are not."""

    def prompt_permission(self, permission_prompt):
        return "allow_once" if permission_prompt.tool_name.startswith(("memory_", "commitment_")) else "deny"

    def prompt_user(self, question, context="", options=()):
        return None


def _runtime(workspace: Path, model: str):
    from wright.application.composition.runtime import RuntimeConfig, assemble_runtime

    return assemble_runtime(RuntimeConfig(workspace=workspace, model=model, no_session_persistence=True),
                            prompter=Prompter(), start_automation=False)


def load_cases(path: Path | None = None) -> list[dict]:
    return json.loads((path or CASES).read_text(encoding="utf-8"))


def _probe_delivery(service, commitments):
    """Exercise the actual claim and delivery path in the worker's disposable database."""
    from wright.domain.policy.memory import due_time

    spaces = sorted({item["space_id"] for item in commitments})
    moments = {due_time(item["due"]) for item in commitments} - {None}
    polls = sorted(moments | {moment - timedelta(microseconds=1) for moment in moments})
    delivered, early = [], []
    original = service.clock

    def record(item):
        if service.clock() < due_time(item.due):
            early.append(item.id)
        delivered.append(item.id)
        return True

    try:
        for moment in polls:
            service.clock = lambda instant=moment: instant
            for _ in range(2):
                service.deliver_reminders(spaces, record)
    finally:
        service.clock = original
    return delivered, early


def run_case(case: dict, model: str) -> dict:
    from wright.application.composition.runtime import shutdown_runtime

    workspace = Path.cwd() / "project"
    workspace.mkdir()
    now = datetime.now().astimezone()
    runtime = _runtime(workspace, model)
    try:
        manager = runtime.agent.memory
        if not manager.directory.is_relative_to(Path.cwd()):
            raise RuntimeError("Memory directory outside isolated workspace")
        seeded = {}
        for item in case.get("seed", []):
            space = item.get("space", "repo")
            if space.startswith("personal:"):
                space = manager.service.ensure_personal_space(space.removeprefix("personal:")).id
            elif space == "repo":
                space = manager.repo_space_id
            made = manager.service.create_commitment(item["content"], space_id=space, due=resolve_due(item["due"], now),
                                                     actor="user")
            seeded[item["key"]] = made.id
        session = runtime.session_state
        start = session.step_count
        replies = [runtime.agent.run(text, max_steps=12) or "" for text in case["say"]]
        calls = [
            {"name": e.call.name, "arguments": e.call.arguments, "ok": None if e.result is None else e.result.ok,
             "error": "" if e.result is None else (e.result.err or "")[:300],
             "commitment": e.result.data.get("commitment") if e.result and isinstance(e.result.data, dict) else None}
            for e in sorted(session.tool_executions.values(), key=lambda e: e.step) if e.step > start
        ]
        commitments = [item.to_dict() for item in manager.service.list_commitments()]
        notifications, early = _probe_delivery(manager.service, commitments)
    finally:
        shutdown_runtime(runtime)
    return {"id": case["id"], "now": now.isoformat(timespec="seconds"), "seeded": seeded, "replies": replies,
            "notifications": notifications, "early": early,
            "calls": calls, "commitments": commitments, "error": runtime.agent.last_error or ""}


def isolated(case: dict, model: str, key: str, sign_in: SignIn | None) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-commit-") as root:
        if sign_in is not None:
            sign_in.copy_to(Path(root) / "home")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WRIGHT_", "OPENAI_", "DEEPSEEK_"))}
        env.update(WRIGHT_HOME=str(Path(root) / "home"), WRIGHT_AUTO_TITLE="0",
                   WRIGHT_PERMISSION_INTERACTIVE="1", DEEPSEEK_API_KEY=key or "sk-offline")
        visible = {k: v for k, v in case.items() if k not in HIDDEN}
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", "--model", model],
                              input=json.dumps(visible), cwd=root, env=env, capture_output=True, text=True,
                              timeout=900)
        clean = (lambda text: text.replace(key, "[redacted]")) if key else (lambda text: text)
        if proc.returncode:
            raise RuntimeError(clean(proc.stderr)[-800:])
        return json.loads(clean(proc.stdout.splitlines()[-1]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--live", action="store_true", help="Required: every case calls a real model")
    parser.add_argument("--model", default=f"deepseek/{FLASH}")
    parser.add_argument("--cases", default="")
    parser.add_argument("--file", type=Path, help="A blind case file instead of the repository cases")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker:
        if Path(os.environ.get("WRIGHT_HOME", "")).resolve() != Path.cwd().resolve() / "home":
            parser.error("Worker requires an isolated home")
        print(json.dumps(run_case(json.loads(sys.stdin.read()), args.model), ensure_ascii=False))
        return
    if not args.live or not args.output:
        parser.error("Pass --live and --output")
    cases = load_cases(args.file)
    sha = digest(cases)
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [case for case in cases if case["id"] in wanted]
        if {case["id"] for case in cases} != wanted:
            parser.error("Unknown case id")
    key, sign_in = "", None
    if args.model.startswith("openai/"):
        sign_in = SignIn()
    else:
        from live_models import _key
        key = _key("DEEPSEEK_API_KEY")
    revision, dirty = _revision()
    meta = {"cases_sha256": sha, "file": args.file.name if args.file else "repository", "model": args.model,
            "runs": args.runs, "revision": revision, "src_dirty": dirty, "subset": bool(args.cases)}
    jobs = [(case, run) for case in cases for run in range(1, args.runs + 1)]
    failed = []
    with args.output.open("x", encoding="utf-8") as output, ThreadPoolExecutor(args.jobs) as pool:
        futures = {pool.submit(isolated, case, args.model, key, sign_in): (case["id"], run) for case, run in jobs}
        for future in as_completed(futures):
            case_id, run = futures[future]
            try:
                row = future.result()
            except Exception as exc:
                failed.append(f"{case_id}#{run}")
                print(failed[-1], "ERROR", exc, flush=True)
                continue
            row.update(run=run, evaluation=meta)
            print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
            print(f"{case_id}#{run} ok", flush=True)
    if failed:
        raise SystemExit(f"Failed cases: {','.join(failed)}")


if __name__ == "__main__":
    main()
