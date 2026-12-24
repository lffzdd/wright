"""Collect new-session answers on a seeded memory store.

    uv run python scripts/live_usage.py --live --model openai/gpt-6-luna --runs 3 --output /tmp/usage.jsonl
    uv run python scripts/live_usage.py --live --cases U01,U05 --output /tmp/sample.jsonl

Each case seeds memories in one session, closes it, then asks one question
in a fresh session of the same project, another project (``"project":
"other"``) or an open personal topic (``"personal"``). A case may also have the
user state things through the agent first (``"say"``: one turn per line, the
next line answering any question). It records the answer,
the tool calls and the memory context the main model received. Checks stay in
this process. Score with scripts/usage_eval.py.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests" / "memory" / "usage_cases.json"
sys.path.insert(0, str(ROOT / "scripts"))

from live_e2e import (  # noqa: E402
    _calls,
    _facts,
    _observe_context,
    _revision,
    _runtime,
    _seed,
    _session_turn,
)
from live_episodes import FLASH, SignIn, digest  # noqa: E402

HIDDEN = ("expect", "capability", "note")


def load_cases(path: Path | None = None) -> list[dict]:
    return json.loads((path or CASES).read_text(encoding="utf-8"))


def run_case(case: dict, model: str) -> dict:
    from wright.application.composition.runtime import shutdown_runtime

    workspace = Path.cwd() / "project"
    workspace.mkdir()
    runtime = _runtime(workspace, model)
    try:
        if not runtime.agent.memory.directory.is_relative_to(Path.cwd()):
            raise RuntimeError("Memory directory outside isolated workspace")
        _seed(runtime.agent.memory, case.get("seed", []))
        # The user states preferences through the agent, answering any question with the scripted next line.
        setup, setup_context = [], []
        for text in case.get("say", []):
            requests = []
            with _observe_context(runtime, requests):
                setup.append(runtime.agent.run(text, max_steps=12) or "")
            setup_context.append(requests)
        if setup:
            runtime.agent.memory.flush_extraction(runtime.session_state)
        setup_calls = _calls(runtime.session_state)
        stored = _facts(runtime.agent.memory)
    finally:
        shutdown_runtime(runtime)
    place = workspace
    if case.get("project") == "other":
        place = Path.cwd() / "other"
        place.mkdir()
    runtime = _runtime(place, model)
    try:
        if case.get("personal"):
            runtime.agent.memory.enter_space(case["personal"])
        manager = runtime.agent.memory
        offered = []
        selector = manager.service.selector
        select = selector.select

        def observe(**kwargs):
            offered.extend([kwargs["fact_manifest"], kwargs["episode_manifest"]])
            return select(**kwargs)

        selector.select = observe
        started = time.monotonic()
        row = _session_turn(runtime, case, all_contexts=True)
        seconds = round(time.monotonic() - started, 2)
        selections = [call.to_dict() for call in manager.meter.selections]
    finally:
        shutdown_runtime(runtime)
    return {"id": case["id"], **{key: row[key] for key in ("answer", "error", "calls", "context")},
            "setup": setup, "setup_calls": setup_calls, "stored": stored, "final": row["final"],
            "setup_context": setup_context, "offered": offered,
            "selections": selections, "seconds": seconds}


def isolated(case: dict, model: str, key: str, sign_in: SignIn | None) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-usage-") as root:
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
