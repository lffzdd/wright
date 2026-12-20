"""Collect isolated memory observations for tests/memory/behavior_cases.json.

    uv run python scripts/live_memory.py --suite dev --runs 3 --output /tmp/dev.jsonl
    uv run python scripts/live_memory.py --output /tmp/memory.jsonl
    uv run python scripts/live_memory.py --cases M01,M43,M47 --output /tmp/sample.jsonl

Uses DeepSeek for real turns and gated extraction. Proposal cases inject a bad
extractor response. Review content, checks and probes per behavior_cases.md.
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
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock, patch

from live_models import _key, _tool_names
from memory_eval import CASES, FLASH, SUITES, digest, load_suite

from wright.application.composition.runtime import (
    RuntimeConfig,
    assemble_runtime,
    shutdown_runtime,
)
from wright.application.memory.dto import WriteRequest
from wright.application.memory.extract import (
    ExtractOutcome,
    extract_batch,
    extract_from_snapshot,
    prepare_extraction,
)
from wright.application.memory.llm_util import SideQueryResult, run_side_query
from wright.domain.model.llm.request import ModelRequest
from wright.domain.model.memory import EpisodeRecord, EvidenceRef
from wright.domain.policy.memory.extract import ExtractDecision, ExtractPolicy


class MemoryPrompter:
    def prompt_permission(self, permission_prompt):
        if permission_prompt.tool_name.startswith("memory_"):
            return "allow_once"
        return "deny"

    def prompt_user(self, question, context="", options=()):
        return None


def facts(manager):
    result = {}
    for fact in manager.service.list_facts(statuses=None):
        row = fact.to_dict()
        if fact.space_id == manager.repo_space_id:
            row["space_id"] = "repo"
        for key in ("last_used_at", "use_count"):
            row.pop(key)
        result[fact.id] = row
    return result


def seed(manager, item):
    space = manager.repo_space_id if item["space"] == "repo" else item["space"]
    confirmed = item.get("origin") == "user_confirmed"
    outcome = manager.service.write_fact(WriteRequest(
        content=item["content"], kind=item["kind"], subject=item["subject"], space_id=space,
        actor="agent" if confirmed else "user", pin=item.get("tier") == "pinned",
        external_texts=(item["content"],) if confirmed else (),
    ))
    if not outcome.ok:
        raise ValueError(outcome.status)
    if confirmed:
        manager.service.confirm_fact(outcome.fact.id)
    return outcome.fact.id


def replay_dialogue(manager, case):
    """Supply frozen turns with deliberately reused local evidence ids."""
    turns = []
    for index, (user, answer) in enumerate(case["dialogue"], 1):
        root = f"run-{index}"
        episode = EpisodeRecord(
            id=f"ep-{root}", session_id="sample", root_run_id=root, project_id=manager.current_project_id,
            goal=user, status="completed", outcome=answer, started_step=0, ended_step=1,
            created_at=manager.service.clock().isoformat(), plan={}, tools=(), agents=(), verification=(),
            usage={}, evidence=(
                EvidenceRef("ev-u-1", "user_statement", "sample", root, message_id=f"u{index}", summary=user),
                EvidenceRef("ev-a-1", "assistant_statement", "sample", root, message_id=f"a{index}", summary=answer),
            ),
        )
        manager.service.save_episode(episode)
        prepared = prepare_extraction({"episode": episode.to_dict()}, manager.service, manager.extract_policy)
        if isinstance(prepared, ExtractOutcome):
            return {"extraction": [asdict(prepared)]}
        turns.append(prepared)

    def query(system, user):
        return run_side_query(manager.selector_llm, system, user, model=manager.selector_llm.model)

    outcome = extract_batch(turns, query=query, service=manager.service)
    return {"extraction": [asdict(outcome)]}


def replay(manager, case, handled=()):
    """Replay evidence, never the shell commands. ``handled`` lists facts the agent saved this turn."""
    session, root = "sample", "run-1"
    evidence = [EvidenceRef("ev-u-1", "user_statement", session, root, message_id="m1", summary=case["user"])]
    for i, item in enumerate(case["trace"], 1):
        status = "succeeded" if item["ok"] else "failed"
        evidence.append(EvidenceRef(
            f"ev-t-{i}", "tool_observation", session, root, tool_call_id=f"call-{i}",
            command=item["command"], ok=item["ok"], execution_status=status,
            summary=f"command={item['command']} status={status} output={item['output']}",
        ))
    # A pre-existing fact alone cannot distinguish a past write from this turn's write.
    tools = ({"name": "memory_write", "status": "succeeded", "ok": True},) if "written" in case else ()
    episode = EpisodeRecord(
        id="ep-sample", session_id=session, root_run_id=root, project_id=manager.current_project_id,
        goal=case["user"], status="completed", outcome="", started_step=0, ended_step=len(case["trace"]),
        created_at=manager.service.clock().isoformat(), plan={}, tools=tools, agents=(), verification=(),
        usage={}, evidence=tuple(evidence),
    )
    manager.service.save_episode(episode)

    def query(system, user):
        if "proposal" in case:
            proposal = dict(case["proposal"], supersedes=next(iter(facts(manager))), source_refs=["ev-u-1"])
            return SideQueryResult(json.dumps({"facts": [proposal]}), False, "", None, 0, "injected")
        return run_side_query(manager.selector_llm, system, user, model=manager.selector_llm.model)

    policy = manager.extract_policy
    if "proposal" in case:
        # Keep exercising write protection even if a future gate skips this turn.
        policy = Mock(spec=ExtractPolicy)
        policy.decide.return_value = ExtractDecision(True, source_refs=("ev-u-1",))
    snapshot = {"episode": episode.to_dict()}
    if handled:
        snapshot.update(memory_activity="fact_already_handled", handled_facts=list(handled))
    outcome = extract_from_snapshot(
        snapshot, query=query, policy=policy,
        directory=manager.directory, service=manager.service,
    )
    return {"extraction": [asdict(outcome)]}


def turn(runtime, case):
    manager = runtime.agent.memory
    session = runtime.session_state
    for message in case.get("history", []):
        session.append_message(message)
    result = {"context": []}
    finalize = manager.finalize_turn

    def capture(*args, **kwargs):
        result["main"] = facts(manager)
        return finalize(*args, **kwargs)

    client = type(runtime.agent.llm)
    send = client.__call__

    def observe(self, request, **kwargs):
        if isinstance(request, ModelRequest):
            blocks = []
            for message in request.messages:
                text = str(message.get("content", ""))
                if message.get("role") == "system":
                    blocks.extend(re.findall(r"<MEMORY_CONTEXT>\n.*?</MEMORY_CONTEXT>", text, re.DOTALL))
                elif message.get("role") == "user" and text.startswith('<system-reminder source="wright-'):
                    if "wright-episode-recall" in text or "wright-fact-recall" in text:
                        blocks.append(text)
            result["context"].append(blocks)
        return send(self, request, **kwargs)

    with patch.object(manager, "finalize_turn", capture), patch.object(client, "__call__", observe):
        result["answer"] = runtime.agent.run(case["user"], max_steps=12)
    if runtime.agent.last_error:
        raise RuntimeError(runtime.agent.last_error)
    manager.flush_extraction(session)
    result["tools"] = _tool_names(session.messages)
    result["extraction"] = [e.to_dict() for e in manager.meter.extractions]
    result["selection"] = [e.to_dict() for e in manager.meter.selections]
    result["injections"] = [e.to_dict() for e in manager.meter.injections]
    return result


def run_case(case, model):
    workspace = Path.cwd() / "project"
    workspace.mkdir()
    for name, content in case.get("files", {}).items():
        path = (workspace / name).resolve()
        if not path.is_relative_to(workspace):
            raise ValueError("File outside case workspace")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    result = {"id": case["id"], "model": model}
    for stage, data in [("turn", case), ("probe", case.get("probe"))]:
        if not data:
            continue
        if data.get("project") == "other":
            workspace = Path.cwd() / "other"
            workspace.mkdir()
        runtime = assemble_runtime(
            RuntimeConfig(workspace=workspace, model=f"deepseek/{model}", no_session_persistence=True),
            prompter=MemoryPrompter(), start_automation=False,
        )
        try:
            manager = runtime.agent.memory
            if any(client.model not in (FLASH, f"deepseek/{FLASH}") for client in (runtime.agent.llm, manager.selector_llm)):
                raise RuntimeError("Memory evaluation requires DeepSeek Flash for both clients")
            if not manager.directory.is_relative_to(Path.cwd()):
                raise RuntimeError("Memory directory outside isolated workspace")
            if data.get("personal"):
                manager.enter_space(data["personal"])
            initial = data.get("seed", [])
            for item in initial if isinstance(initial, list) else [initial]:
                seed(manager, item)
            handled = (seed(manager, data["written"]),) if "written" in data else ()
            before = facts(manager)
            if "dialogue" in data:
                row = replay_dialogue(manager, data)
            else:
                row = replay(manager, data, handled) if "trace" in data else turn(runtime, data)
            row.update(before=before, final=facts(manager), session=runtime.session_state.session_id,
                       project=manager.current_project_id, transport=runtime.agent.llm.transport_name)
            row["changes"] = [c.to_dict() for c in manager.service.changes()]
            result[stage] = row
        finally:
            shutdown_runtime(runtime)
    return result


def isolated(case, model, key):
    with tempfile.TemporaryDirectory(prefix="wright-memory-") as root:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WRIGHT_", "OPENAI_", "DEEPSEEK_"))}
        env.update(WRIGHT_HOME=str(Path(root) / "home"), WRIGHT_AUTO_TITLE="0",
                   WRIGHT_PERMISSION_INTERACTIVE="1", DEEPSEEK_API_KEY=key)
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--worker", "--model", model],
            input=json.dumps({k: v for k, v in case.items() if k not in ("expect", "check", "capability")}),
            cwd=root, env=env, capture_output=True, text=True, timeout=360,
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr.replace(key, "[redacted]")[-500:])
        return json.loads(proc.stdout.splitlines()[-1].replace(key, "[redacted]"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", help="Comma-separated IDs, default all")
    parser.add_argument("--model", choices=[FLASH], default=FLASH)
    parser.add_argument("--suite", choices=SUITES, help="Complete extraction benchmark, Flash only")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--blind-file", type=Path)
    parser.add_argument("--blind-sha256")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        if Path(os.environ.get("WRIGHT_HOME", "")).resolve() != Path.cwd() / "home":
            parser.error("Worker requires an isolated home")
        print(json.dumps(run_case(json.load(sys.stdin), args.model), ensure_ascii=False))
        return
    if args.suite:
        if args.cases:
            parser.error("Suites require the complete case set and DeepSeek Flash")
        try:
            cases = load_suite(args.suite, args.blind_file, args.blind_sha256)
        except (KeyError, ValueError, OSError) as exc:
            parser.error(str(exc))
        root = CASES.parents[2]
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        dirty = subprocess.check_output(["git", "status", "--porcelain", "--", "src"], cwd=root)
        evaluation = {
            "suite": args.suite, "runs": args.runs, "cases_sha256": digest(cases),
            "revision": revision, "src_dirty": bool(dirty),
        }
    else:
        if args.blind_file or args.blind_sha256 or args.runs != 1:
            parser.error("Repeated runs and blind options require --suite")
        cases = {c["id"]: c for c in json.loads(CASES.read_text(encoding="utf-8"))}
    ids = args.cases.split(",") if args.cases else list(cases)
    if args.runs < 1 or not args.output or set(ids) - cases.keys() or len(set(ids)) != len(ids) or args.jobs < 1:
        parser.error("Provide --output and valid case IDs")
    key = _key("DEEPSEEK_API_KEY")
    if not key:
        parser.error("DEEPSEEK_API_KEY missing")
    failed = []
    with args.output.open("x", encoding="utf-8") as output, ThreadPoolExecutor(args.jobs) as pool:
        jobs = {
            pool.submit(isolated, cases[i], args.model, key): (i, run)
            for run in range(1, args.runs + 1) for i in ids
        }
        for job in as_completed(jobs):
            case_id, run = jobs[job]
            try:
                row = job.result()
                if args.suite:
                    row.update(evaluation=evaluation, run=run)
            except Exception as exc:
                failed.append(f"{case_id}#{run}")
                print(failed[-1], "ERROR", exc, flush=True)
                continue
            print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
            print(row["id"], row["turn"].get("tools", []), [e["status"] for e in row["turn"]["extraction"]], flush=True)
    if failed:
        raise SystemExit(f"Failed cases: {','.join(failed)}")


if __name__ == "__main__":
    main()
