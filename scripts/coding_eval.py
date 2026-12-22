"""Measure how well Wright fixes real problems from this repository's history.

Not part of pytest: it needs network and uses the ChatGPT plan. Each task in
``coding_tasks.json`` names a commit that fixed something. Wright gets the tree
before that commit, without history, and a description of the problem. The
tests of the commit are added only after it has finished.

    uv run python scripts/coding_eval.py --check       # no model: are the tasks sound?
    uv run python scripts/coding_eval.py               # all tasks once on GPT-6 Luna
    uv run python scripts/coding_eval.py --tasks archive-fork,tool-duration --runs 3

Results go to ``.wright/evals/coding/``: one JSON file per call of this script,
with the patch and the answer of every run, and next to it a folder with the
requests of each run, to find out where the tokens went.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from live_episodes import SignIn, _revision  # noqa: E402

TASKS = ROOT / "scripts" / "coding_tasks.json"
RESULTS = ROOT / ".wright" / "evals" / "coding"
# Shorter than the time a copied sign-in is good for.
RUN_SECONDS = 1_200
GRADE_SECONDS = 180

PROMPT = """{task}

Notes on this environment:
- Nobody can answer questions or confirm a plan. Make the change now.
- There is no network. The project's Python is `.venv/bin/python`; run tests with `.venv/bin/python -m pytest -q -n0 <file>`.
- Do not commit."""


def _tree(revision: str, target: Path, *paths: str) -> None:
    archive = subprocess.run(["git", "archive", revision, *paths], cwd=ROOT, capture_output=True, check=True).stdout
    subprocess.run(["tar", "x", "-C", str(target)], input=archive, check=True)


def _git(work: Path, *args: str) -> str:
    identity = ["-c", "user.name=eval", "-c", "user.email=eval@localhost"]
    return subprocess.run(["git", *identity, *args], cwd=work, capture_output=True, text=True, check=True).stdout


def prepare(task: dict, work: Path) -> None:
    work.mkdir()
    _tree(task["fix"] + "^", work)
    # A copy inside the project, because the sandbox does not read this checkout.
    clone = ["-Rc"] if sys.platform == "darwin" else ["-R", "--reflink=auto"]
    subprocess.run(["cp", *clone, str(ROOT / ".venv"), str(work / ".venv")], check=True)
    for path in (work / ".venv").glob("lib/python*/site-packages/_editable_impl_wright.pth"):
        path.write_text(str(work / "src"))
    _git(work, "init", "-q")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "start")


def grade(task: dict, work: Path) -> tuple[bool, str]:
    """Run the commit's tests; the ones the task does not cover are left out."""
    shutil.rmtree(work / "tests")
    _tree(task["fix"], work, "tests")
    env = {key: value for key, value in os.environ.items() if not key.startswith("WRIGHT_")}
    env["PYTHONPATH"] = str(work / "src")
    try:
        done = subprocess.run(
            [str(work / ".venv/bin/python"), "-m", "pytest", "-q", "-n0", "-p", "no:cacheprovider",
             "--tb=short", "-rA", *task["files"]],
            cwd=work, env=env, capture_output=True, text=True, timeout=GRADE_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return False, "tests timed out"
    lines = {}
    for line in done.stdout.splitlines():
        match = re.match(r"(PASSED|FAILED|ERROR) \S+?\.py(?:::(.*))?$", line.split(" - ")[0])
        if match:
            lines[match[2] or "collection"] = match[1]
    failed = [name for name in task["targets"] if lines.get(name) != "PASSED"]
    broken = [name for name, state in lines.items()
              if state != "PASSED" and name not in failed and name not in task.get("ignore", ())]
    if not failed and not broken:
        return True, ""
    return False, f"not fixed: {failed}; broken: {broken}\n{done.stdout[-3_000:]}"


def check(task: dict) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-coding-") as root:
        work = Path(root) / "work"
        prepare(task, work)
        before, _ = grade(task, work)
        shutil.rmtree(work / "src")
        _tree(task["fix"], work, "src")
        after, detail = grade(task, work)
    return {"id": task["id"], "ok": not before and after, "before": before, "after": after, "detail": detail}


def run(task: dict, model: str, max_steps: int, sign_in: SignIn, logs: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-coding-") as root:
        work, home = Path(root) / "work", Path(root) / "home"
        prepare(task, work)
        sign_in.copy_to(home)
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("WRIGHT_", "OPENAI_", "DEEPSEEK_")) and key != "VIRTUAL_ENV"}
        env["PATH"] = os.pathsep.join(part for part in env["PATH"].split(os.pathsep)
                                      if not part.startswith(str(ROOT)))
        env.update(WRIGHT_HOME=str(home), WRIGHT_AUTO_TITLE="0")
        command = [str(ROOT / ".venv/bin/python"), "-m", "wright.main", "-p", "-", "--model", model, "--output", "json",
                   "--permission-mode", "bypass", "--max-steps", str(max_steps), "--workspace", str(work)]
        started = time.monotonic()
        try:
            done = subprocess.run(command, input=PROMPT.format(task=task["task"]), cwd=work, env=env,
                                  capture_output=True, text=True, timeout=RUN_SECONDS)
            result = json.loads(done.stdout.splitlines()[-1]) if done.stdout.strip() else {
                "status": "crashed", "error": done.stderr[-2_000:]}
        except subprocess.TimeoutExpired:
            result = {"status": "timeout", "seconds": time.monotonic() - started}
        for number, log in enumerate(home.glob("projects/*/requests/*.jsonl")):
            shutil.copyfile(log, logs / f"{task['id']}-{time.time_ns()}-{number}.jsonl")
        _git(work, "add", "-A")
        patch = _git(work, "diff", "--cached", "HEAD")
        passed, detail = grade(task, work)
    return {"id": task["id"], "passed": passed, "detail": detail, "patch": patch, **result}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="only verify that each fix makes its tests pass")
    parser.add_argument("--tasks", default="", help="comma-separated task ids")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--model", default="openai/gpt-6-luna")
    parser.add_argument("--max-steps", type=int, default=100)
    args = parser.parse_args()
    tasks = json.loads(TASKS.read_text())
    if args.tasks:
        wanted = args.tasks.split(",")
        if unknown := set(wanted) - {task["id"] for task in tasks}:
            parser.error(f"unknown tasks: {sorted(unknown)}")
        tasks = [task for task in tasks if task["id"] in wanted]
    with ThreadPoolExecutor(args.jobs) as pool:
        if args.check:
            rows = list(pool.map(check, tasks))
            for row in rows:
                print("ok  " if row["ok"] else "BAD ", row["id"], "" if row["ok"] else row)
            raise SystemExit(not all(row["ok"] for row in rows))
        sign_in = SignIn()
        rows = []
        started = time.strftime("%Y%m%d-%H%M%S")
        RESULTS.mkdir(parents=True, exist_ok=True)
        output, logs = RESULTS / f"{started}.json", RESULTS / started
        logs.mkdir()
        for row in pool.map(lambda task: run(task, args.model, args.max_steps, sign_in, logs), tasks * args.runs):
            rows.append(row)
            usage = row.get("usage") or {}
            print(f"{'pass' if row['passed'] else 'FAIL'} {row['id']:<24} {row['status']:<10} "
                  f"steps={row.get('steps', '-')} seconds={round(row.get('seconds') or 0)} "
                  f"tokens={usage.get('total_tokens', '-')}", flush=True)
            head, dirty = _revision()
            output.write_text(json.dumps({"model": args.model, "revision": head, "dirty": dirty, "rows": rows},
                                         ensure_ascii=False, indent=1))
    done = [row for row in rows if row.get("steps")]
    print(f"\n{sum(row['passed'] for row in rows)}/{len(rows)} passed")
    if done:
        print(f"median steps {statistics.median(row['steps'] for row in done)}, "
              f"seconds {statistics.median(row['seconds'] for row in done):.0f}")
    print(output)


if __name__ == "__main__":
    main()
