"""Collect turn-recall runs against a seeded memory store.

    uv run python scripts/live_recall.py --live --model openai/gpt-6-luna --runs 3 --output /tmp/recall.jsonl
    uv run python scripts/live_recall.py --live --cases R01,R07 --output /tmp/sample.jsonl

A case file holds one corpus (facts and episodes, each with a stable key) and
cases that ask one question each. Every run seeds a fresh store with the
whole corpus, optionally enters a personal topic, and calls the real turn
recall (ranking, selector, expansion) once. It records which keys reached the
selector's lists, which the selector chose and how long it took. Expected
keys stay in the parent process. Score with scripts/recall_eval.py.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests" / "memory" / "recall_cases.json"
OTHER_PROJECT = "alpha"
sys.path.insert(0, str(ROOT / "scripts"))

from live_e2e import Prompter, _revision  # noqa: E402
from live_episodes import FLASH, SignIn, digest  # noqa: E402

HIDDEN = ("targets", "allowed", "capability", "note")
FACT_ID = re.compile(r"^- (f-[0-9a-f]{16}) \| ", re.MULTILINE)


def load_cases(path: Path | None = None) -> dict:
    return json.loads((path or CASES).read_text(encoding="utf-8"))


def _space(manager, name: str) -> str:
    if name == "repo":
        return manager.repo_space_id
    if name == "other":
        return manager.service.ensure_repo_space(OTHER_PROJECT, f"/work/{OTHER_PROJECT}").id
    if name.startswith("personal:"):
        return manager.service.ensure_personal_space(name.removeprefix("personal:")).id
    return name


def _seed(manager, corpus: dict, project: str) -> dict[str, str]:
    from wright.application.memory.dto import WriteRequest
    from wright.domain.model.memory.episode import EpisodeRecord

    keys: dict[str, str] = {}
    clock = 0
    for item in corpus.get("facts", []):
        outcome = manager.service.write_fact(WriteRequest(
            content=item["content"], kind=item.get("kind", "fact"), subject=item.get("subject", "project"),
            space_id=_space(manager, item.get("space", "repo")), actor="user",
            pin=item.get("tier") == "pinned", force_new=True,
        ))
        if not outcome.ok or outcome.fact is None:
            raise ValueError(f"seed {item['key']}: {outcome.status} {outcome.message}")
        keys[outcome.fact.id] = item["key"]
    for item in corpus.get("episodes", []):
        clock += 1
        episode_id = f"ep-{item['key']}"
        manager.service.save_episode(EpisodeRecord(
            id=episode_id, session_id="earlier", goal=item["goal"], status=item.get("status", "completed"),
            outcome=item.get("outcome", ""), started_step=0, ended_step=1,
            created_at=f"2026-11-{1 + clock % 28:02d}T10:00:00+00:00", plan={},
            tools=tuple(item.get("tools", ({"name": "shell", "status": "succeeded"},))), agents=(),
            verification=tuple(item.get("verification", ())),
            usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            project_id=project if item.get("project", "repo") == "repo" else OTHER_PROJECT,
            project_root=f"/work/{project}", root_run_id=f"run-{episode_id}",
        ))
        keys[episode_id] = item["key"]
    return keys


def _embed_all(service) -> None:
    """The first use works through the store in the background; measure what comes after."""
    from wright.application.memory.vectors import embedded_texts

    texts = embedded_texts(service.list_facts(), service.list_episodes())
    for _ in range(60):
        service.vectors.closest("warm up", texts)
        if len(service.store.list_vectors(service.vectors.model, list(texts))) == len(texts):
            return
        time.sleep(0.5)
    raise RuntimeError("the embedding model did not answer")


def run_case(data: dict, model: str) -> dict:
    from wright.application.composition.runtime import (
        RuntimeConfig,
        assemble_runtime,
        shutdown_runtime,
    )

    workspace = Path.cwd() / "project"
    workspace.mkdir()
    runtime = assemble_runtime(RuntimeConfig(workspace=workspace, model=model, no_session_persistence=True),
                               prompter=Prompter(), start_automation=False)
    try:
        manager = runtime.agent.memory
        if not manager.directory.is_relative_to(Path.cwd()):
            raise RuntimeError("Memory directory outside isolated workspace")
        project = manager.current_project_id
        keys = _seed(manager, data["corpus"], project)
        if data.get("personal"):
            manager.enter_space(data["personal"])
        if os.environ.get("WRIGHT_MEMORY_EMBEDDING_MODEL"):
            if manager.service.vectors is None:
                raise RuntimeError("the embedding model is not in use")
            _embed_all(manager.service)
        selector = manager.service.selector
        passes: list[dict] = []
        select = selector.select

        def observe(**kwargs):
            started = time.monotonic()
            choice = select(**kwargs)
            offered = FACT_ID.findall(kwargs.get("fact_manifest", "")) + re.findall(
                r"^- (ep-[\w-]+) \| ", kwargs.get("episode_manifest", ""), re.MULTILINE)
            passes.append({
                "offered": [keys.get(item, item) for item in dict.fromkeys(offered)],
                "chosen": [keys.get(item, item) for item in (*choice.fact_ids, *choice.episode_ids)],
                "search_terms": list(choice.search_terms),
                "failed": bool(choice.failed),
                "seconds": round(time.monotonic() - started, 2),
            })
            return choice

        selector.select = observe
        started = time.monotonic()
        context = manager._prepare_context(data["query"], project_id=project, session_id="now")
        elapsed = round(time.monotonic() - started, 2)
        call = manager.meter.selections[-1]
        return {
            "id": data["id"],
            "skip": context.selector_skip_reason,
            "failed": call.status == "failed",
            "passes": passes,
            "facts": [keys.get(item.id, item.id) for item in context.facts],
            "episodes": [keys.get(item.id, item.id) for item in context.episodes],
            "seconds": elapsed,
            "attempts": call.attempts,
            "tokens": call.total_tokens,
        }
    finally:
        shutdown_runtime(runtime)


def isolated(data: dict, model: str, key: str, sign_in: SignIn | None, embedding: tuple[str, str] = ("", "")) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-recall-") as root:
        if sign_in is not None:
            sign_in.copy_to(Path(root) / "home")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WRIGHT_", "OPENAI_", "DEEPSEEK_"))}
        env.update(WRIGHT_HOME=str(Path(root) / "home"), WRIGHT_AUTO_TITLE="0", DEEPSEEK_API_KEY=key or "sk-offline")
        if embedding[0]:
            home = Path(root) / "home"
            home.mkdir(exist_ok=True)
            (home / "providers.json").write_text(json.dumps({"providers": {"siliconflow": {
                "name": "SiliconFlow", "base_url": "https://api.siliconflow.cn/v1"}}}), encoding="utf-8")
            env.update(WRIGHT_MEMORY_EMBEDDING_MODEL=embedding[0], SILICONFLOW_API_KEY=embedding[1])
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", "--model", model],
                              input=json.dumps(data), cwd=root, env=env, capture_output=True, text=True,
                              timeout=600)
        secrets = [secret for secret in (key, embedding[1]) if secret]

        def clean(text: str) -> str:
            for secret in secrets:
                text = text.replace(secret, "[redacted]")
            return text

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
    parser.add_argument("--embedding", default="", help="Also recall by meaning, such as siliconflow/BAAI/bge-m3")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker:
        if Path(os.environ.get("WRIGHT_HOME", "")).resolve() != Path.cwd().resolve() / "home":
            parser.error("Worker requires an isolated home")
        print(json.dumps(run_case(json.loads(sys.stdin.read()), args.model), ensure_ascii=False))
        return
    if not args.live or not args.output:
        parser.error("Pass --live and --output")
    suite = load_cases(args.file)
    sha = digest(suite)
    cases = suite["cases"]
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
    embedding = ("", "")
    if args.embedding:
        from live_models import _key
        embedding = (args.embedding, _key("SILICONFLOW_API_KEY"))
    revision, dirty = _revision()
    meta = {"cases_sha256": sha, "file": args.file.name if args.file else "repository", "model": args.model,
            "runs": args.runs, "embedding": args.embedding, "revision": revision, "src_dirty": dirty, "subset": bool(args.cases)}
    jobs = [(case, run) for case in cases for run in range(1, args.runs + 1)]
    failed = []
    with args.output.open("x", encoding="utf-8") as output, ThreadPoolExecutor(args.jobs) as pool:
        futures = {}
        for case, run in jobs:
            # The selector sees the question and the store, never the expected keys.
            visible = {k: v for k, v in case.items() if k not in HIDDEN}
            futures[pool.submit(isolated, {**visible, "corpus": suite["corpus"]}, args.model, key, sign_in, embedding)] = (
                case["id"], run)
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
