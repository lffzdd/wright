"""Collect episode observations for tests/memory/episode_cases.json.

    uv run python scripts/live_episodes.py --output /tmp/episodes.jsonl            # scripted model, offline
    uv run python scripts/live_episodes.py --live --runs 3 --output /tmp/live.jsonl  # DeepSeek Flash
    uv run python scripts/live_episodes.py --live --model openai/gpt-6-luna ...      # ChatGPT sign-in
    uv run python scripts/live_episodes.py --cases E01,E05 --output /tmp/sample.jsonl

Each case runs in a fresh WRIGHT_HOME and workspace through the real runtime,
so tools, permissions, finalize and extraction run as in a session. Scripted
cases replay ``turns[].script`` as the main model's replies; side queries get
an empty answer. Live cases (``--live``) ignore scripts and use Flash for
every request. Score with scripts/episode_eval.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CASES_FILE = ROOT / "tests" / "memory" / "episode_cases.json"
FLASH = "deepseek-flash"
SIDE_REPLY = json.dumps({"selected_facts": [], "selected_episodes": [], "declined": [], "facts": []})


def load_cases(path: Path = CASES_FILE) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(cases: list[dict]) -> str:
    return hashlib.sha256(json.dumps(cases, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def validate_observations(rows: list[dict], cases: list[dict]) -> None:
    """A missing worker or mixed revisions must not look like a passing suite."""
    if not rows:
        raise ValueError("No observations")
    meta = rows[0]["evaluation"]
    if any(row["evaluation"] != meta for row in rows):
        raise ValueError("Inconsistent evaluation metadata")
    ids = {case["id"] for case in cases}
    if meta.get("subset"):
        ids &= {row["id"] for row in rows}
    expected = {(key, run) for key in ids for run in range(1, meta["runs"] + 1)}
    actual = {(row["id"], row["run"]) for row in rows}
    if expected != actual or len(actual) != len(rows):
        raise ValueError("Missing, duplicate or unexpected observations")


class AllowAll:
    """The workspace is a throwaway directory, so every tool may run."""

    def prompt_permission(self, permission_prompt):
        return "allow_once"

    def prompt_user(self, question, context="", options=()):
        return None


def _git(workspace: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=workspace, capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _prepare(case: dict, workspace: Path) -> None:
    workspace.mkdir()
    for name, content in case.get("files", {}).items():
        path = (workspace / name).resolve()
        if not path.is_relative_to(workspace.resolve()):
            raise ValueError("File outside case workspace")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    if case.get("git"):
        for args in (("init", "-q", "-b", "main"), ("config", "user.email", "eval@example.invalid"),
                     ("config", "user.name", "eval"), ("add", "-A"), ("commit", "-q", "-m", "initial")):
            subprocess.run(["git", *args], cwd=workspace, check=True, capture_output=True)


def _scripted_llm(queue: list[dict]):
    sys.path.insert(0, str(ROOT))
    from tests.responses import response

    def call(self, request, *, tools=None, response_format=None):
        if tools:
            reply = queue.pop(0) if queue else {"content": "SCRIPT EXHAUSTED"}
            yield response(content=reply.get("content"), calls=reply.get("calls", ()))
        else:
            yield response(content=SIDE_REPLY)

    return call


def _calls(session, start_step: int, end_step: int) -> list[dict]:
    rows = []
    for execution in sorted(session.tool_executions.values(), key=lambda e: (e.step, e.call.id)):
        if not start_step < execution.step <= end_step:
            continue
        result = execution.result
        rows.append({
            "id": execution.call.id, "name": execution.call.name, "arguments": execution.call.arguments,
            "status": execution.status, "ok": None if result is None else bool(result.ok),
            "error": "" if result is None else (result.err or "")[:400],
            "output": "" if result is None else json.dumps(result.data, ensure_ascii=False, default=str)[-600:],
        })
    return rows


def run_case(case: dict, live: bool, model: str = f"deepseek/{FLASH}") -> dict:
    from wright.application.composition.runtime import (
        RuntimeConfig,
        assemble_runtime,
        shutdown_runtime,
    )
    from wright.application.memory.turn_snapshot import root_run_identity
    from wright.infrastructure.llm.llm import LLMClient

    workspace = Path.cwd() / "project"
    _prepare(case, workspace)
    queue = [] if live else [reply for item in case["turns"] for reply in item.get("script", [])]
    runtime = assemble_runtime(
        RuntimeConfig(workspace=workspace, model=model, no_session_persistence=True),
        prompter=AllowAll(), start_automation=False,
    )
    turns = []
    try:
        manager = runtime.agent.memory
        session = runtime.session_state
        if not manager.directory.is_relative_to(Path.cwd()):
            raise RuntimeError("Memory directory outside isolated workspace")
        patcher = patch.object(LLMClient, "__call__", _scripted_llm(queue)) if not live else None
        if patcher:
            patcher.start()
        try:
            for item in case["turns"]:
                if "rewind_to" in item:
                    # Same steps as SessionService.rewind, without its re-send queue.
                    before = {run.run_id: run.root_run_id or run.run_id for run in session.runs.values()}
                    session.truncate_history(turns[item["rewind_to"]]["message_index"])
                    discard = getattr(runtime.agent.memory, "discard_turns", None)  # absent before M1.3
                    if discard is not None:
                        discard(session, [root for run_id, root in before.items() if run_id not in session.runs])
                head = _git(workspace, "rev-parse", "HEAD")
                message_index, start_step = len(session.message_records), session.step_count
                answer = runtime.agent.run(item["user"], max_steps=item.get("max_steps", 16))
                root, _ = root_run_identity(session)
                after = _git(workspace, "rev-parse", "HEAD")
                commits = _git(workspace, "rev-list", f"{head}..{after}").split() if head and after != head else []
                turns.append({
                    "user": item["user"], "answer": answer or "", "root_run_id": root,
                    "message_index": message_index, "error": runtime.agent.last_error or "",
                    "calls": _calls(session, start_step, session.step_count), "commits": commits,
                })
            manager.flush_extraction(session)
        finally:
            if patcher:
                patcher.stop()
        episodes = [e.to_dict() for e in manager.service.list_episodes(project_ids=[manager.current_project_id])]
        extraction = [e.to_dict() for e in manager.meter.extractions]
    finally:
        shutdown_runtime(runtime)
    for item in turns:
        item.pop("message_index")
    return {"id": case["id"], "live": live, "turns": turns, "episodes": episodes,
            "extraction": extraction, "unused_script": len(queue)}


class SignIn:
    """Hands each worker a copy of the user's ChatGPT sign-in.

    Only this process refreshes, against the real Wright home: a worker that
    refreshed its own copy could rotate the refresh token and sign the user
    out. A copy keeps at least MARGIN seconds, longer than a case may run.
    """

    MARGIN = 900 + 600

    def __init__(self) -> None:
        import threading

        from wright.infrastructure.chatgpt.oauth import LocalChatGPTAuth
        from wright.infrastructure.chatgpt.store import ChatGPTStore

        self._lock = threading.Lock()
        self._auth = LocalChatGPTAuth()
        self._store = ChatGPTStore()
        if not self._auth.sharing_enabled():
            raise SystemExit("Sign in with ChatGPT in Wright first (plan usage on)")

    def copy_to(self, home: Path) -> None:
        import shutil
        import time

        with self._lock:
            profile = self._store.load_profile()
            if profile.expires_at - time.time() < self.MARGIN:
                self._auth._refresh(profile)
            target = home / "chatgpt"
            target.mkdir(parents=True, mode=0o700)
            shutil.copy2(self._store.root() / "host.json", target / "host.json")
            # A refresh token works once. Without one, a copy that outlives its access token only stops working.
            copied = json.loads((self._store.root() / "profile.json").read_text())
            copied["refresh_token"] = ""
            (target / "profile.json").touch(mode=0o600)
            (target / "profile.json").write_text(json.dumps(copied))
        (home / "providers.json").write_text(json.dumps({"providers": {"openai": {"enabled": True}}}))


def isolated(case: dict, live: bool, key: str, model: str, sign_in: SignIn | None) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-episodes-") as root:
        if sign_in is not None:
            sign_in.copy_to(Path(root) / "home")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WRIGHT_", "OPENAI_", "DEEPSEEK_"))}
        # Commands in the case resolve tools from the system, not this checkout's venv.
        venv = os.environ.get("VIRTUAL_ENV", "")
        env.pop("VIRTUAL_ENV", None)
        env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                      if not (venv and p.startswith(venv)))
        env.update(WRIGHT_HOME=str(Path(root) / "home"), WRIGHT_AUTO_TITLE="0",
                   WRIGHT_PERMISSION_INTERACTIVE="1", DEEPSEEK_API_KEY=key or "sk-offline")
        command = [sys.executable, str(Path(__file__).resolve()), "--worker", "--model", model] + (["--live"] if live else [])
        proc = subprocess.run(command, input=json.dumps(case), cwd=root, env=env,
                              capture_output=True, text=True, timeout=600)
        if proc.returncode:
            raise RuntimeError(proc.stderr.replace(key, "[redacted]")[-800:] if key else proc.stderr[-800:])
        return json.loads(proc.stdout.splitlines()[-1].replace(key, "[redacted]") if key else proc.stdout.splitlines()[-1])


def _revision() -> tuple[str, bool]:
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "src"], cwd=ROOT,
                                capture_output=True, text=True).stdout.strip())
    return head, dirty


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--model", default=f"deepseek/{FLASH}")
    parser.add_argument("--cases", default="")
    parser.add_argument("--file", default=str(CASES_FILE))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--output", required=False)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(run_case(json.loads(sys.stdin.read()), args.live, args.model), ensure_ascii=False))
        return
    cases = load_cases(Path(args.file))
    sha = digest(cases)
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [case for case in cases if case["id"] in wanted]
    key, sign_in = "", None
    if args.live and args.model.startswith("openai/"):
        sign_in = SignIn()
    elif args.live:
        sys.path.insert(0, str(ROOT / "scripts"))
        from live_models import _key
        key = _key("DEEPSEEK_API_KEY")
    revision, dirty = _revision()
    meta = {"cases_sha256": sha, "file": Path(args.file).name, "live": args.live, "model": args.model,
            "runs": args.runs, "revision": revision, "src_dirty": dirty}
    jobs = [(case, run) for case in cases for run in range(1, args.runs + 1)]
    rows = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(isolated, case, args.live, key, args.model, sign_in): (case["id"], run) for case, run in jobs}
        for future in as_completed(futures):
            case_id, run = futures[future]
            try:
                row = future.result()
            except Exception as exc:
                row = {"id": case_id, "error": str(exc)}
            row.update(run=run, evaluation=meta)
            rows.append(row)
            print(f"{case_id}#{run} {'error' if 'error' in row and not row.get('turns') else 'ok'}", file=sys.stderr)
    rows.sort(key=lambda row: (row["id"], row["run"]))
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
