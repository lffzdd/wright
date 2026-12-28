"""Measure how well Wright fixes real problems from the history of this and other repositories.

Not part of pytest: it needs network and uses the ChatGPT plan. Each task in
``coding_tasks*.json`` names a commit that fixed something: in Wright itself
(``own``), in four Python projects (``external``), in TypeScript projects
(``frontend``) and in repositories with more than ten thousand source files
(``large``). Wright gets the tree before that commit, without history, and a
description of the problem. The tests of the commit are added only after it has
finished.

    uv run python scripts/coding_eval.py --check       # no model: are the tasks sound?
    uv run python scripts/coding_eval.py               # Wright's own tasks once on GPT-6 Luna
    uv run python scripts/coding_eval.py --set external
    uv run python scripts/coding_eval.py --set frontend,large --jobs 2
    uv run python scripts/coding_eval.py --set external --blocks minimal
    uv run python scripts/coding_eval.py --tasks archive-fork,tool-duration --runs 3

Results go to ``.wright/evals/coding/``: one JSON file per call of this script,
with the patch and the answer of every run, and next to it a folder with the
requests of each run, to find out where the tokens went. The commits and the
dependencies of other projects are kept in ``.wright/evals/repos/``; the
``frontend`` and ``large`` sets need a few GB there, Node 24 with corepack, and
Go 1.27. ``coding_projects.py`` says how these projects are installed and tested.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from coding_projects import (  # noqa: E402
    IGNORED,
    PROJECTS,
    TEST_FILE,
    clean_environment,
    drop_downloads,
)
from live_episodes import SignIn, _revision  # noqa: E402

TASKS = {"own": ROOT / "scripts" / "coding_tasks.json",
         **{name: ROOT / "scripts" / f"coding_tasks_{name}.json" for name in ("external", "frontend", "large")}}
REPOS = ROOT / ".wright" / "evals" / "repos"
# What the tests of each project need besides its own dependencies.
TEST_PACKAGES = {
    "networkx/networkx": ["numpy", "scipy"],
    "pylint-dev/pylint": ["py", "six", "pytest-benchmark", "gitpython", "setuptools", "typing-extensions"],
    "scrapy/scrapy": ["attrs", "pexpect", "psutil", "pyftpdlib", "pygments", "pytest-twisted",
                      "pytest-rerunfailures", "sybil", "httpx"],
    "sympy/sympy": ["hypothesis"],
}
RESULTS = ROOT / ".wright" / "evals" / "coding"
# Shorter than the time a copied sign-in is good for.
RUN_SECONDS = 1_200
GRADE_SECONDS = 400

PROMPT = """{task}

Notes on this environment:
- Nobody can answer questions or confirm a plan. Make the change now.
{note}
- Do not commit."""
NOTE = ("- There is no network. The project's Python is `.venv/bin/python`; "
        "run tests with `.venv/bin/python -m pytest -q -n0 <file>`.")


def _project(task: dict):
    """How to handle the project, for those that need more than a plain Python environment."""
    return PROJECTS.get(task.get("repo", ""))


def _repo(task: dict) -> Path:
    if project := _project(task):
        return REPOS / project.folder
    return REPOS / task["repo"].split("/")[1] if "repo" in task else ROOT


def _venv(task: dict) -> Path:
    return REPOS / (_repo(task).name + ".venv") if "repo" in task else ROOT / ".venv"


def fetch(tasks: list[dict]) -> None:
    """Get the commits of other projects, and one environment per project."""
    for task in tasks:
        if "repo" not in task:
            continue
        repo = _repo(task)
        if not repo.is_dir():
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
        known = subprocess.run(["git", "cat-file", "-e", task["fix"] + "^^{tree}"], cwd=repo, capture_output=True)
        if known.returncode:
            url = f"https://github.com/{task['repo']}.git"
            subprocess.run(["git", "fetch", "-q", "--depth=2", url, task["fix"]], cwd=repo, check=True)
        if project := _project(task):
            project.install(REPOS, task, lambda target, task=task: _tree(_repo(task), task["fix"] + "^", target))
            continue
        venv = _venv(task)
        if (venv / "ready").is_file():
            continue
        with tempfile.TemporaryDirectory(prefix="wright-coding-") as source:
            _tree(repo, task["fix"], Path(source))
            python = ["--python", str(venv / "bin/python")]
            subprocess.run(["uv", "venv", "-q", "--clear", "--python", "3.12", str(venv)], check=True)
            subprocess.run(["uv", "pip", "install", "-q", *python, source, "pytest", "pytest-xdist", "pytest-timeout",
                            *TEST_PACKAGES[task["repo"]]], check=True,
                           # Some take their version from Git tags, which are not here.
                           env={**os.environ, "SETUPTOOLS_SCM_PRETEND_VERSION": "99.0"})
        # Each run imports the project from its own directory; its metadata stays, some projects read it.
        shutil.rmtree(next(venv.glob(f"lib/python*/site-packages/{task['repo'].split('/')[1]}")))
        (venv / "ready").touch()
    drop_downloads(REPOS)


def _tree(repo: Path, revision: str, target: Path, *paths: str) -> None:
    archive = subprocess.run(["git", "archive", revision, *paths], cwd=repo, capture_output=True, check=True).stdout
    # ``m``: with the time of extraction. Svelte's tests reuse output that is newer than its source.
    subprocess.run(["tar", "xm", "-C", str(target)], input=archive, check=True)


def _git(work: Path, *args: str) -> str:
    identity = ["-c", "user.name=eval", "-c", "user.email=eval@localhost",
                # A large commit starts a background job that would still write while the directory is removed.
                "-c", "maintenance.auto=false"]
    return subprocess.run(["git", *identity, *args], cwd=work, capture_output=True, text=True, check=True).stdout


def prepare(task: dict, work: Path) -> None:
    if project := _project(task):
        project.place(REPOS, task, work)
        _tree(_repo(task), task["fix"] + "^", work)
        project.finish(work)
        with (work / ".gitignore").open("a") as ignored:
            ignored.write(IGNORED)
        _start(work)
        return
    work.mkdir()
    _tree(_repo(task), task["fix"] + "^", work)
    # A copy inside the project, because the sandbox does not read this checkout.
    clone = ["-Rc"] if sys.platform == "darwin" else ["-R", "--reflink=auto"]
    subprocess.run(["cp", *clone, str(_venv(task)), str(work / ".venv")], check=True)
    for path in (work / ".venv").glob("lib/python*/site-packages/_editable_impl_wright.pth"):
        path.write_text(str(work / "src"))
    if "repo" in task:
        packages = next((work / ".venv").glob("lib/python*/site-packages"))
        (packages / "project.pth").write_text(str(work))
        with (work / ".gitignore").open("a") as ignored:
            ignored.write("\n.venv\n")
    _start(work)
    if "repo" in task:
        _git(work, "tag", f"{_repo(task).name}-99.0")  # SymPy reads its version from such a tag.


def _start(work: Path) -> None:
    _git(work, "init", "-q")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "start")


def _changed(task: dict) -> list[str]:
    names = subprocess.run(["git", "diff", "--name-only", "--diff-filter=d", task["fix"] + "^", task["fix"]],
                           cwd=_repo(task), capture_output=True, text=True, check=True).stdout
    return names.splitlines()


def _restore_tests(task: dict, work: Path) -> None:
    """Undo what the run did to test files, then add the commit's versions."""
    _git(work, "add", "-A")
    start = _git(work, "rev-list", "--max-parents=0", "HEAD").strip()
    # Without renames, so that a moved test file counts as one removed and one added.
    changes = _git(work, "diff", "--cached", "--no-renames", "--name-status", "-z", start).split("\0")
    for state, name in zip(changes[::2], changes[1::2], strict=False):
        if TEST_FILE.search(name):
            if state == "A":
                (work / name).unlink(missing_ok=True)
            else:
                _git(work, "checkout", "-q", start, "--", name)
    _tree(_repo(task), task["fix"], work, *(name for name in _changed(task) if TEST_FILE.search(name)))


def _test(command: list[str], cwd: Path, env: dict[str, str], seconds: int) -> str | None:
    """The output of the tests, or None when they took too long."""
    # A group of its own: servers that the tests started end with them.
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               text=True, errors="replace", start_new_session=True)
    try:
        return process.communicate(timeout=seconds)[0]
    except subprocess.TimeoutExpired:
        return None
    finally:
        _kill_group(process)


def _kill_group(process: subprocess.Popen) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def outcomes(task: dict, work: Path) -> tuple[dict[str, str], str]:
    """The result of every test in the commit's version of the test files."""
    if project := _project(task):
        _restore_tests(task, work)
        with tempfile.TemporaryDirectory(prefix="wright-coding-home-") as home:
            output = _test(project.command(task, work), project.directory(task, work), clean_environment(HOME=home), project.grade_seconds)
        return ({}, "tests timed out") if output is None else (project.results(output, work), output[-3_000:])
    if (work / "tests").is_dir():
        shutil.rmtree(work / "tests")
        _tree(_repo(task), task["fix"], work, "tests")
    else:
        _tree(_repo(task), task["fix"], work, *(name for name in _changed(task) if "/tests/" in name))
    env = {key: value for key, value in os.environ.items() if not key.startswith("WRIGHT_")}
    env["PYTHONPATH"] = str(work if "repo" in task else work / "src")
    command = [str(work / ".venv/bin/python"), "-m", "pytest", "-q", "-n0", "-p", "no:cacheprovider",
               "--tb=short", "-rA", *(["--timeout=60"] if "repo" in task else []),
               # Tests of details the task text does not mention.
               *(f"--deselect={name}" for name in task.get("deselect", ())), *task["files"]]
    output = _test(command, work, env, GRADE_SECONDS)
    if output is None:
        return {}, "tests timed out"
    lines = {}
    for line in output.splitlines():
        match = re.match(r"(PASSED|FAILED|ERROR) \S+?\.py(?:::(.*))?$", line.split(" - ")[0])
        if match:
            lines[match[2] or "collection"] = match[1]
    return lines, output[-3_000:]


def grade(task: dict, work: Path) -> tuple[bool, str]:
    """Whether the commit's tests pass; the ones the task does not cover are left out."""
    lines, output = outcomes(task, work)
    failed = [name for name in task["targets"] if lines.get(name) != "PASSED"]
    broken = [name for name, state in lines.items()
              if state != "PASSED" and name not in failed and name not in task.get("ignore", ())]
    if not failed and not broken:
        return True, ""
    return False, f"not fixed: {failed}; broken: {broken}\n{output}"


def check(task: dict) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-coding-", ignore_cleanup_errors=True) as root:
        work = Path(root).resolve() / "work"  # Vite mixes up a path with symbolic links and its target.
        prepare(task, work)
        before, _ = outcomes(task, work)
        if "repo" in task:
            _tree(_repo(task), task["fix"], work, *_changed(task))
        else:
            shutil.rmtree(work / "src")
            _tree(ROOT, task["fix"], work, "src")
        after, detail = outcomes(task, work)
    fixed = [name for name, state in after.items() if state == "PASSED" and before.get(name) != "PASSED"]
    failing = [name for name, state in after.items() if state != "PASSED"]
    ok = bool(task["targets"]) and set(task["targets"]) <= set(fixed) and set(failing) <= set(task.get("ignore", ()))
    # ``fixed`` and ``failing`` are what a new task needs as ``targets`` and ``ignore``.
    return {"id": task["id"], "ok": ok, "fixed": fixed, "failing": failing, "detail": detail}


def run(task: dict, model: str, max_steps: int, effort: str, blocks: str, sign_in: SignIn, logs: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="wright-coding-", ignore_cleanup_errors=True) as root:
        work, home = Path(root).resolve() / "work", Path(root) / "home"
        prepare(task, work)
        sign_in.copy_to(home)
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("WRIGHT_", "OPENAI_", "DEEPSEEK_")) and key != "VIRTUAL_ENV"}
        env["PATH"] = os.pathsep.join(part for part in env["PATH"].split(os.pathsep)
                                      if not part.startswith(str(ROOT)))
        env.update(WRIGHT_HOME=str(home), WRIGHT_AUTO_TITLE="0", WRIGHT_REASONING_EFFORT=effort, WRIGHT_BLOCKS=blocks,
                   # The fixes are public: without this, a run could look them up.
                   WRIGHT_DISABLED_TOOLS="web_search,web_fetch,http_request", WRIGHT_SANDBOX_NETWORK_POLICY="deny",
                   WRIGHT_SANDBOX_LOCAL_SERVERS="1")  # some projects test against servers they start
        command = [str(ROOT / ".venv/bin/python"), "-m", "wright.main", "-p", "-", "--model", model, "--output", "json",
                   "--permission-mode", "bypass", "--max-steps", str(max_steps), "--workspace", str(work)]
        project = _project(task)
        note = project.note if project else NOTE
        started = time.monotonic()
        process = subprocess.Popen(command, cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            output, errors = process.communicate(PROMPT.format(task=task["task"], note=note), timeout=RUN_SECONDS)
            result = json.loads(output.splitlines()[-1]) if output.strip() else {
                "status": "crashed", "error": errors[-2_000:]}
        except subprocess.TimeoutExpired:
            result = {"status": "timeout", "seconds": time.monotonic() - started}
            process.terminate()  # Wright ends its own commands, which have groups of their own.
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=10)
        finally:
            _kill_group(process)
        for number, log in enumerate(home.glob("projects/*/requests/*.jsonl")):
            shutil.copyfile(log, logs / f"{task['id']}-{time.time_ns()}-{number}.jsonl")
        _git(work, "add", "-A")
        patch = _git(work, "diff", "--cached", "HEAD")
        passed, detail = grade(task, work)
    return {"id": task["id"], "passed": passed, "detail": detail, "patch": patch, **result}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="only verify that each fix makes its tests pass")
    parser.add_argument("--set", default="own", help=f"which tasks: {', '.join(TASKS)} or all; several with commas")
    parser.add_argument("--tasks", default="", help="comma-separated task ids")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--model", default="openai/gpt-6-luna")
    parser.add_argument("--max-steps", type=int, default=100)
    parser.add_argument("--effort", default="default", help="reasoning effort: default, low, medium, high or max")
    parser.add_argument("--blocks", default="all", help="what Wright is put together from: minimal, coding, all or block ids")
    args = parser.parse_args()
    chosen = set(TASKS) if args.set == "all" else set(args.set.split(","))
    if unknown := chosen - set(TASKS):
        parser.error(f"unknown sets: {sorted(unknown)}")
    sets = [path for name, path in TASKS.items() if name in chosen]
    tasks = [task for path in sets for task in json.loads(path.read_text())]
    if args.tasks:
        wanted = args.tasks.split(",")
        if unknown := set(wanted) - {task["id"] for task in tasks}:
            parser.error(f"unknown tasks: {sorted(unknown)}")
        tasks = [task for task in tasks if task["id"] in wanted]
    fetch(tasks)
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
        for row in pool.map(lambda task: run(task, args.model, args.max_steps, args.effort, args.blocks, sign_in, logs), tasks * args.runs):
            rows.append(row)
            usage = row.get("usage") or {}
            print(f"{'pass' if row['passed'] else 'FAIL'} {row['id']:<24} {row['status']:<10} "
                  f"steps={row.get('steps', '-')} seconds={round(row.get('seconds') or 0)} "
                  f"tokens={usage.get('total_tokens', '-')}", flush=True)
            head, dirty = _revision()
            output.write_text(json.dumps({"model": args.model, "effort": args.effort, "blocks": args.blocks, "revision": head, "dirty": dirty, "rows": rows},
                                         ensure_ascii=False, indent=1))
    done = [row for row in rows if row.get("steps")]
    print(f"\n{sum(row['passed'] for row in rows)}/{len(rows)} passed")
    if done:
        print(f"median steps {statistics.median(row['steps'] for row in done)}, "
              f"seconds {statistics.median(row['seconds'] for row in done):.0f}")
    print(output)


if __name__ == "__main__":
    main()
