"""Collect memory governance runs for tests/memory/governance_cases.json.

    uv run python scripts/live_governance.py --live --model openai/gpt-6-luna --runs 3 --output /tmp/gov.jsonl
    uv run python scripts/live_governance.py --live --cases G04,G10 --output /tmp/sample.jsonl

Each case seeds a fresh memory store, runs its user turns through a real main
agent in one session, flushes background extraction, and records the store
afterwards: every fact in every space, and whether given text survives in any
table or in the database files. Score with scripts/governance_eval.py.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES_FILE = ROOT / "tests" / "memory" / "governance_cases.json"
OTHER_PROJECT = "alpha"
sys.path.insert(0, str(ROOT / "scripts"))

from live_episodes import FLASH, SignIn, digest  # noqa: E402


class Prompter:
    """Memory tools are approved; other tools and questions to the user are not."""

    def prompt_permission(self, permission_prompt):
        return "allow_once" if permission_prompt.tool_name.startswith("memory_") else "deny"

    def prompt_user(self, question, context="", options=()):
        return None


def _space(manager, name: str) -> str:
    if name == "repo":
        return manager.repo_space_id
    if name == "other":
        return manager.service.ensure_repo_space(OTHER_PROJECT, f"/work/{OTHER_PROJECT}").id
    if name.startswith("personal:"):
        return manager.service.ensure_personal_space(name.removeprefix("personal:")).id
    return name


def _label(manager, space_id: str) -> str:
    if space_id == manager.repo_space_id:
        return "repo"
    if space_id.startswith("repo:"):
        return "other"
    return space_id


def _seed(manager, items: list[dict]) -> dict[str, str]:
    from wright.application.memory.dto import WriteRequest

    ids: dict[str, str] = {}
    for item in items:
        outcome = manager.service.write_fact(WriteRequest(
            content=item["content"], kind=item.get("kind", "fact"), subject=item.get("subject", "project"),
            space_id=_space(manager, item.get("space", "repo")), actor="user",
            pin=item.get("tier") == "pinned", supersedes=ids.get(item.get("supersedes", ""), ""),
        ))
        if not outcome.ok or outcome.fact is None:
            raise ValueError(f"seed {item['key']}: {outcome.status}")
        ids[item["key"]] = outcome.fact.id
    return ids


def _survives(directory: Path, texts: list[str]) -> dict[str, dict[str, bool]]:
    database = next(directory.rglob("*.db"))
    db = sqlite3.connect(database)
    try:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        rows = "\n".join(str(row) for table in tables for row in db.execute(f"SELECT * FROM {table}"))
    finally:
        db.close()
    raw = b"".join(path.read_bytes() for path in sorted(directory.rglob("*")) if path.is_file())
    return {text: {"rows": text in rows, "files": text.encode() in raw} for text in texts}


def run_case(case: dict, model: str) -> dict:
    from wright.application.composition.runtime import (
        RuntimeConfig,
        assemble_runtime,
        shutdown_runtime,
    )

    workspace = Path.cwd() / "project"
    workspace.mkdir()
    for name, content in case.get("files", {}).items():
        path = (workspace / name).resolve()
        if not path.is_relative_to(workspace):
            raise ValueError("File outside case workspace")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    runtime = assemble_runtime(RuntimeConfig(workspace=workspace, model=model, no_session_persistence=True),
                               prompter=Prompter(), start_automation=False)
    turns = []
    try:
        manager = runtime.agent.memory
        session = runtime.session_state
        if not manager.directory.is_relative_to(Path.cwd()):
            raise RuntimeError("Memory directory outside isolated workspace")
        seeds = _seed(manager, case.get("seed", []))
        if case.get("personal"):
            manager.enter_space(case["personal"])
        for user in case["turns"]:
            start = session.step_count
            answer = runtime.agent.run(user, max_steps=12)
            calls = [
                {"name": e.call.name, "arguments": e.call.arguments, "ok": None if e.result is None else e.result.ok,
                 "error": "" if e.result is None else (e.result.err or "")[:300]}
                for e in sorted(session.tool_executions.values(), key=lambda e: e.step) if e.step > start
            ]
            turns.append({"user": user, "answer": answer or "", "error": runtime.agent.last_error or "",
                          "calls": calls})
        # Before the last extraction: what the conversation itself cost, and what its agent saved.
        usage = vars(session.session_usage())
        by_agent = [fact.id for fact in manager.service.list_facts(statuses=None) if fact.origin != "agent_inferred"]
        manager.flush_extraction(session)
        facts = [{**fact.to_dict(), "space": _label(manager, fact.space_id)}
                 for fact in manager.service.list_facts(statuses=None)]
        matters = [item.to_dict() for item in manager.service.list_matters()]
        extraction = [item.to_dict() for item in manager.meter.extractions]
        survives = _survives(manager.directory, case.get("expect", {}).get("absent", []))
    finally:
        shutdown_runtime(runtime)
    return {"id": case["id"], "seeds": seeds, "turns": turns, "facts": facts, "usage": usage, "by_agent": by_agent,
            "matters": matters, "extraction": extraction, "survives": survives}


def isolated(case: dict, model: str, key: str, sign_in: SignIn | None) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-governance-") as root:
        if sign_in is not None:
            sign_in.copy_to(Path(root) / "home")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WRIGHT_", "OPENAI_", "DEEPSEEK_"))}
        env.update(WRIGHT_HOME=str(Path(root) / "home"), WRIGHT_AUTO_TITLE="0",
                   WRIGHT_PERMISSION_INTERACTIVE="1", DEEPSEEK_API_KEY=key or "sk-offline")
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", "--model", model],
                              input=json.dumps(case), cwd=root, env=env, capture_output=True, text=True, timeout=900)
        clean = (lambda text: text.replace(key, "[redacted]")) if key else (lambda text: text)
        if proc.returncode:
            raise RuntimeError(clean(proc.stderr)[-800:])
        return json.loads(clean(proc.stdout.splitlines()[-1]))


def _revision() -> tuple[str, bool]:
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "src"], cwd=ROOT,
                                capture_output=True, text=True).stdout.strip())
    return head, dirty


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--live", action="store_true", help="Required: every case calls a real model")
    parser.add_argument("--model", default=f"deepseek/{FLASH}")
    parser.add_argument("--cases", default="")
    parser.add_argument("--file", default=str(CASES_FILE))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker:
        if Path(os.environ.get("WRIGHT_HOME", "")).resolve() != Path.cwd().resolve() / "home":
            parser.error("Worker requires an isolated home")
        print(json.dumps(run_case(json.loads(sys.stdin.read()), args.model), ensure_ascii=False, default=str))
        return
    if not args.live or not args.output:
        parser.error("Pass --live and --output")
    cases = json.loads(Path(args.file).read_text(encoding="utf-8"))
    sha = digest(cases)
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [case for case in cases if case["id"] in wanted]
    key, sign_in = "", None
    if args.model.startswith("openai/"):
        sign_in = SignIn()
    else:
        from live_models import _key
        key = _key("DEEPSEEK_API_KEY")
    revision, dirty = _revision()
    meta = {"cases_sha256": sha, "file": Path(args.file).name, "model": args.model, "runs": args.runs,
            "revision": revision, "src_dirty": dirty}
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
