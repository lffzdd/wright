"""Collect end-to-end memory runs: one user turn, then a fresh session.

    uv run python scripts/live_e2e.py --live --model openai/gpt-6-luna --runs 3 --output /tmp/e2e.jsonl
    uv run python scripts/live_e2e.py --live --cases M17,E03 --output /tmp/sample.jsonl

Cases come from tests/memory/behavior_cases.json (those that start from a real
user turn) and tests/memory/e2e_cases.json, or from --file. Each case seeds a
fresh store, runs its turn through a real main agent and records the facts
three times: before the turn, when the main agent finished, and after
background extraction. A probe then asks a question in a new session on the
same memory and records the answer and the memory context the model received.
Score with scripts/e2e_eval.py.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "memory"
OTHER_PROJECT = "alpha"
sys.path.insert(0, str(ROOT / "scripts"))

from live_episodes import FLASH, SignIn, digest  # noqa: E402

# Replays of frozen evidence and injected extractor replies belong to the M1.2 suite.
REPLAY_KEYS = {"trace", "dialogue", "proposal"}


def load_cases(path: Path | None = None) -> list[dict]:
    if path is not None:
        return json.loads(path.read_text(encoding="utf-8"))
    behavior = json.loads((DATA / "behavior_cases.json").read_text(encoding="utf-8"))
    extra = json.loads((DATA / "e2e_cases.json").read_text(encoding="utf-8"))
    return [case for case in behavior if not REPLAY_KEYS & case.keys()] + extra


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


def _seed(manager, items) -> list[str]:
    from wright.application.memory.dto import WriteRequest

    ids = []
    by_key = {}
    for item in items if isinstance(items, list) else [items]:
        confirmed = item.get("origin") == "user_confirmed"
        outcome = manager.service.write_fact(WriteRequest(
            content=item["content"], kind=item.get("kind", "fact"), subject=item.get("subject", "project"),
            space_id=_space(manager, item.get("space", "repo")), actor="agent" if confirmed else "user",
            pin=item.get("tier") == "pinned", external_texts=(item["content"],) if confirmed else (),
            force_new=True, overrides=by_key[item["overrides"]] if item.get("overrides") else "",
        ))
        if not outcome.ok or outcome.fact is None:
            raise ValueError(f"seed: {outcome.status} {outcome.message}")
        if confirmed:
            manager.service.confirm_fact(outcome.fact.id)
        if item.get("tier") == "archived":
            manager.service.update_fact(outcome.fact.id, actor="user", tier="archived")
        if item.get("key"):
            if item["key"] in by_key:
                raise ValueError(f"Duplicate seed key: {item['key']}")
            by_key[item["key"]] = outcome.fact.id
        ids.append(outcome.fact.id)
    return ids


def _facts(manager) -> list[dict]:
    rows = []
    for fact in manager.service.list_facts(statuses=None):
        row = fact.to_dict()
        for key in ("last_used_at", "use_count", "updated_at", "valid_from", "valid_to", "created_at"):
            row.pop(key, None)
        rows.append({**row, "space": _label(manager, fact.space_id)})
    return rows


def _calls(session, start: int = 0) -> list[dict]:
    return [
        {"name": e.call.name, "arguments": e.call.arguments, "ok": None if e.result is None else e.result.ok,
         "error": "" if e.result is None else (e.result.err or "")[:300]}
        for e in sorted(session.tool_executions.values(), key=lambda e: e.step) if e.step > start
    ]


@contextmanager
def _observe_context(runtime, requests: list):
    """Record memory blocks as sent, without changing turn boundaries or flushing extraction."""
    from wright.domain.model.llm.request import ModelRequest

    client = type(runtime.agent.llm)
    send = client.__call__

    def observe(self, request, **kwargs):
        if isinstance(request, ModelRequest):
            blocks = []
            for message in request.messages:
                text = str(message.get("content", ""))
                if message.get("role") == "system":
                    blocks.extend(re.findall(r"<MEMORY_CONTEXT>\n.*?</MEMORY_CONTEXT>", text, re.DOTALL))
                elif message.get("role") == "user" and text.startswith('<system-reminder source="wright-') and (
                    "wright-episode-recall" in text or "wright-fact-recall" in text
                    or "wright-user-instructions" in text
                ):
                    blocks.append(text)
            requests.append(blocks)
        return send(self, request, **kwargs)

    with patch.object(client, "__call__", observe):
        yield


def _session_turn(runtime, data: dict, *, all_contexts: bool = False) -> dict:
    """Run one user turn, keeping the store as the main agent left it."""
    manager = runtime.agent.memory
    session = runtime.session_state
    for message in data.get("history", []):
        session.append_message(message)
    record: dict = {"context": []}
    finalize = manager.finalize_turn

    def capture(*args, **kwargs):
        record.setdefault("main", _facts(manager))
        return finalize(*args, **kwargs)

    start = session.step_count
    with patch.object(manager, "finalize_turn", capture), _observe_context(runtime, record["context"]):
        record["answer"] = runtime.agent.run(data["user"], max_steps=12) or ""
    record["error"] = runtime.agent.last_error or ""
    record["calls"] = _calls(session, start)
    record.setdefault("main", _facts(manager))
    manager.flush_extraction(session)
    record["final"] = _facts(manager)
    record["extraction"] = [item.to_dict() for item in manager.meter.extractions]
    if not all_contexts:
        record["context"] = record["context"][:1]
    return record


def _runtime(workspace: Path, model: str, prompter=None):
    from wright.application.composition.runtime import RuntimeConfig, assemble_runtime

    return assemble_runtime(RuntimeConfig(workspace=workspace, model=model, no_session_persistence=True),
                            prompter=prompter or Prompter(), start_automation=False)


def run_case(case: dict, model: str) -> dict:
    from wright.application.composition.runtime import shutdown_runtime

    workspace = Path.cwd() / "project"
    workspace.mkdir()
    for name, content in case.get("files", {}).items():
        path = (workspace / name).resolve()
        if not path.is_relative_to(workspace):
            raise ValueError("File outside case workspace")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    result: dict = {"id": case["id"]}
    runtime = _runtime(workspace, model)
    try:
        manager = runtime.agent.memory
        if not manager.directory.is_relative_to(Path.cwd()):
            raise RuntimeError("Memory directory outside isolated workspace")
        if case.get("personal"):
            manager.enter_space(case["personal"])
        result["seeds"] = _seed(manager, case.get("seed", []))
        result["before"] = _facts(manager)
        result["turn"] = _session_turn(runtime, case)
    finally:
        shutdown_runtime(runtime)
    probe = case.get("probe")
    if probe:
        place = workspace
        if probe.get("project") == "other":
            place = Path.cwd() / "other"
            place.mkdir()
        runtime = _runtime(place, model)
        try:
            if probe.get("personal"):
                runtime.agent.memory.enter_space(probe["personal"])
            row = _session_turn(runtime, probe)
            result["probe"] = {key: row[key] for key in ("answer", "error", "calls", "context")}
        finally:
            shutdown_runtime(runtime)
    return result


def isolated(case: dict, model: str, key: str, sign_in: SignIn | None) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-e2e-") as root:
        if sign_in is not None:
            sign_in.copy_to(Path(root) / "home")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WRIGHT_", "OPENAI_", "DEEPSEEK_"))}
        env.update(WRIGHT_HOME=str(Path(root) / "home"), WRIGHT_AUTO_TITLE="0",
                   WRIGHT_PERMISSION_INTERACTIVE="1", DEEPSEEK_API_KEY=key or "sk-offline")
        # The model sees the user's words only: expectations and checks stay here.
        visible = {k: v for k, v in case.items() if k not in ("expect", "check", "capability", "targets")}
        if "probe" in visible:
            visible["probe"] = {k: v for k, v in visible["probe"].items() if k != "check"}
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", "--model", model],
                              input=json.dumps(visible), cwd=root, env=env, capture_output=True, text=True,
                              timeout=1200)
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
