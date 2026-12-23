"""How ``coding_eval.py`` installs and tests the projects of the ``frontend`` and ``large`` sets.

Every project has a kind (Python, Node or Go) that knows four things: how to
install what the tests need, how to put a copy of it into a working directory,
how to run the tests, and how to read the result of each test.

The code of these projects is not trusted. Installs run without lifecycle
scripts where the package manager allows it, and neither installs nor tests see
the environment variables of the user.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

# Files that belong to the tests. Before grading they are put back to the state of the fix.
TEST_FILE = re.compile(r"(^|/)(tests?|testing|testdata|__tests__)/|_test\.go$|\.(test|spec)\.[jt]sx?$")
# Written into ``.gitignore`` of the working directory: what this script adds.
IGNORED = "\n.venv\n.eval\n"


def clean_environment(**extra: str) -> dict[str, str]:
    kept = {key: os.environ[key] for key in ("PATH", "LANG", "TERM", "TMPDIR") if key in os.environ}
    return {**kept, "LANG": kept.get("LANG", "en_US.UTF-8"), **extra}


def copy_tree(source: Path, target: Path) -> None:
    """Copy a directory to a new place; on APFS, Btrfs and XFS it takes almost no space."""
    if sys.platform == "darwin":
        # One call for the whole tree. ``cp -Rc`` clones file by file, which takes
        # a minute for the ten thousands of small files in here.
        if ctypes.CDLL(None, use_errno=True).clonefile(os.fsencode(source), os.fsencode(target), 0) == 0:
            return
        shutil.rmtree(target, ignore_errors=True)
    clone = ["-Rc"] if sys.platform == "darwin" else ["-R", "--reflink=auto"]
    subprocess.run(["cp", *clone, str(source), str(target)], check=True)


class Project:
    """Shared part. ``folder`` tells apart projects whose repositories have the same name."""

    grade_seconds = 400

    def __init__(self, folder: str, note: str) -> None:
        self.folder = folder
        self.note = note

    def environment(self, repos: Path, task: dict) -> Path:
        return repos / f"{self.folder}.env"

    def install(self, repos: Path, task: dict, export: Callable[[Path], None]) -> None:
        """``export`` writes the tree before the fix into a directory."""
        raise NotImplementedError

    def place(self, repos: Path, task: dict, work: Path) -> None:
        """Create the working directory; the sources are added afterwards."""
        copy_tree(self.environment(repos, task), work)

    def finish(self, work: Path) -> None:
        """What is left to do when the sources are there too."""

    def directory(self, task: dict, work: Path) -> Path:
        """Where the tests run: Vitest, for example, takes its settings from the package under test."""
        return work / task.get("directory", ".")

    def command(self, task: dict, work: Path) -> list[str]:
        raise NotImplementedError

    def results(self, output: str, work: Path) -> dict[str, str]:
        raise NotImplementedError


class PythonProject(Project):
    """The environment is ``.venv``; the project itself is imported from the working directory."""

    def __init__(self, folder: str, note: str, python: str, packages: list[str], plugins: dict[str, str],
                 generate: list[str]) -> None:
        """``plugins``: test plugins in the repository, as directory and module.
        ``generate``: arguments for Python that write files the tests need."""
        super().__init__(folder, note)
        self.python, self.packages, self.plugins, self.generate = python, packages, plugins, generate

    def install(self, repos, task, export):
        target = self.environment(repos, task)
        if (target / "ready").is_file():
            return
        venv = target / ".venv"
        # uv keeps its interpreters and its cache in the home directory.
        env = clean_environment(HOME=str(Path.home()))
        with tempfile.TemporaryDirectory(prefix="wright-coding-") as source:
            export(Path(source))
            subprocess.run(["uv", "venv", "-q", "--clear", "--python", self.python, str(venv)], check=True, env=env)
            subprocess.run(["uv", "pip", "install", "-q", "--python", str(venv / "bin/python"),
                            *self.packages], cwd=source, check=True, env=env)
            if self.plugins:
                subprocess.run(["uv", "pip", "install", "-q", "--no-deps", "--python", str(venv / "bin/python"),
                                *(f"./{name}" for name in self.plugins)], cwd=source, check=True, env=env)
        # Their metadata stays; the code comes from the working directory.
        for module in self.plugins.values():
            shutil.rmtree(next(venv.glob(f"lib/python*/site-packages/{module}")))
        (target / "ready").touch()

    def place(self, repos, task, work):
        work.mkdir()
        copy_tree(self.environment(repos, task) / ".venv", work / ".venv")
        packages = next((work / ".venv").glob("lib/python*/site-packages"))
        (packages / "project.pth").write_text("".join(f"{work / name}\n" for name in (".", *self.plugins)))

    def finish(self, work):
        subprocess.run([str(work / ".venv/bin/python"), *self.generate], cwd=work, check=True,
                       env=clean_environment(HOME=str(work / ".venv")), stdout=subprocess.DEVNULL)

    def command(self, task, work):
        return [str(work / ".venv/bin/python"), "-m", "pytest", "-q", "-n0", "-p", "no:cacheprovider",
                "--tb=short", "-rA", "--timeout=60", *task["files"]]

    def results(self, output, work):
        lines = {}
        for line in output.splitlines():
            match = re.match(r"(PASSED|FAILED|ERROR) \S+?\.py(?:::(.*))?$", line.split(" - ")[0])
            if match:
                lines[match[2] or "collection"] = match[1]
        return lines


class NodeProject(Project):
    """A pnpm workspace tested with Vitest. The environment is its ``node_modules`` directories."""

    def __init__(self, folder: str, note: str, packages: tuple[str, ...] = ()) -> None:
        super().__init__(folder, note)
        self.packages = packages

    def environment(self, repos, task):
        # The dependencies change between two fixes of one project.
        return repos / f"{self.folder}.{task['id']}.env"

    def install(self, repos, task, export):
        target = self.environment(repos, task)
        if (target / ".eval" / "ready").is_file():
            return
        shutil.rmtree(target, ignore_errors=True)
        tools = repos / "node"
        # A home of its own, so that no token from the user's .npmrc is sent or readable by name.
        # Corepack gets the pnpm version that the project names.
        env = clean_environment(HOME=str(tools / "home"), COREPACK_HOME=str(tools / "corepack"),
                                COREPACK_ENABLE_DOWNLOAD_PROMPT="0", CI="1")
        (tools / "home").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="wright-coding-", dir=repos) as root:
            source = Path(root).resolve()
            export(source)
            filters = [f"--filter={name}..." for name in self.packages]
            subprocess.run(["corepack", "pnpm", *filters, "install", "--frozen-lockfile", "--ignore-scripts",
                            "--package-import-method=clone-or-copy", f"--store-dir={tools / 'store'}"],
                           cwd=source, env=env, check=True, stdout=subprocess.DEVNULL)
            for directory, names, _ in os.walk(source):
                if "node_modules" in names:
                    names.remove("node_modules")
                    moved = target / Path(directory).relative_to(source) / "node_modules"
                    moved.parent.mkdir(parents=True, exist_ok=True)
                    (Path(directory) / "node_modules").rename(moved)
        (target / ".eval").mkdir()
        (target / ".eval" / "ready").touch()

    def command(self, task, work):
        report = work / ".eval" / "report.json"
        report.unlink(missing_ok=True)
        files = [os.path.relpath(work / name, self.directory(task, work)) for name in task["files"]]
        return ["node", str(work / "node_modules/vitest/vitest.mjs"), "run", "--reporter=json", f"--outputFile={report}",
                "--maxWorkers=2", *task.get("options", ()), *files]

    def results(self, output, work):
        report = work / ".eval" / "report.json"
        if not report.is_file():
            return {}
        lines: dict[str, str] = {}
        for file in json.loads(report.read_text())["testResults"]:
            name = os.path.relpath(Path(file["name"]).resolve(), work.resolve())
            if not file["assertionResults"] and file["status"] != "passed":
                lines[name] = "FAILED"
            for test in file["assertionResults"]:
                if test["status"] in {"passed", "failed"}:
                    key = f"{name} > {test['fullName'].strip()}"
                    # The same title twice counts as passed only when both passed.
                    if lines.get(key) != "FAILED":
                        lines[key] = test["status"].upper()
        return lines


class GoProject(Project):
    """The dependencies are in the repository. The environment is a build cache and a script that uses it."""

    # After a change deep down much has to be compiled again.
    grade_seconds = 900
    GO = """#!/bin/sh
# go, with a build cache that is filled for this project.
root=$(cd "$(dirname "$0")/.." && pwd)
export GOCACHE="$root/.eval/cache" GOFLAGS="-trimpath -p=4 -gcflags=all=-dwarf=false" CGO_ENABLED=0 GOTOOLCHAIN=local GOPROXY=off GOTELEMETRY=off
exec go "$@"
"""

    def install(self, repos, task, export):
        target = self.environment(repos, task) / ".eval"
        ready = target / f"ready-{task['id']}"
        if ready.is_file():
            return
        target.mkdir(parents=True, exist_ok=True)
        (target / "go").write_text(self.GO)
        (target / "go").chmod(0o755)
        with tempfile.TemporaryDirectory(prefix="wright-coding-", dir=repos) as root:
            source = Path(root)
            export(source)
            # Filled in place: the script finds its cache through its own location.
            (source / ".eval").symlink_to(target)
            env = clean_environment(HOME=str(source), GOCACHE=str(target / "cache"), GOFLAGS="-trimpath -p=4 -gcflags=all=-dwarf=false",
                                    CGO_ENABLED="0", GOTOOLCHAIN="local", GOPROXY="off", GOTELEMETRY="off")
            subprocess.run(["go", "test", "-run=^$", *self._packages(task)], cwd=source, env=env, check=True,
                           stdout=subprocess.DEVNULL)
        ready.touch()

    @staticmethod
    def _packages(task: dict) -> list[str]:
        return sorted({"./" + str(Path(name).parent) for name in task["files"]})

    def command(self, task, work):
        return [str(work / ".eval/go"), "test", "-json", "-vet=off", "-count=1", "-timeout=300s",
                *task.get("options", ()), *self._packages(task)]

    def results(self, output, work):
        lines: dict[str, str] = {}
        packages = {}
        for line in output.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            state = {"pass": "PASSED", "fail": "FAILED"}.get(event.get("Action", ""))
            if state is None:
                continue
            if event.get("Test"):
                lines[f"{event['Package']} {event['Test']}"] = state
            elif event.get("Package"):
                packages[event["Package"]] = state
        for name, state in packages.items():
            # It did not compile, or it ended before its tests did.
            if state == "FAILED" and not any(key.startswith(name + " ") and value == "FAILED" for key, value in lines.items()):
                lines[name] = state
        return lines


_VITEST = ("- There is no network. The dependencies are installed; pnpm is not. "
           "Run tests with `node_modules/.bin/vitest run <file>`{where}.")



def drop_downloads(repos: Path) -> None:
    """The packages are in the environments now; the store of pnpm would double their size."""
    shutil.rmtree(repos / "node" / "store", ignore_errors=True)


PROJECTS: dict[str, Project] = {
    "vuejs/core": NodeProject("vue", _VITEST.format(where=" in the root directory")),
    "sveltejs/svelte": NodeProject("svelte", _VITEST.format(where=" in the root directory"), ("svelte",)),
    "TanStack/query": NodeProject("query", _VITEST.format(where=" in the directory of a package, for example `packages/query-core`")
                                  + " Only what `react-query` needs is installed.",
                                  ("@tanstack/react-query",)),
    "kubernetes/kubernetes": GoProject(
        "kubernetes",
        "- There is no network. Use `.eval/go` instead of `go`, for example `.eval/go test ./pkg/<package>`: "
        "it has a filled build cache, without it every command compiles for minutes."),
    "home-assistant/core": PythonProject(
        "home-assistant",
        "- There is no network. The project's Python is `.venv/bin/python`; run tests with "
        "`.venv/bin/python -m pytest -q -n0 <file>`. Only the dependencies of the core are installed, "
        "not those of every integration.",
        "3.14",
        ["-r", "requirements.txt", "-c", "homeassistant/package_constraints.txt", "freezegun", "mock-open", "pydantic", "pytest", "pytest-aiohttp",
         "pytest-asyncio", "pytest-freezer", "pytest-socket", "pytest-timeout", "pytest-unordered",
         "pytest-xdist", "requests-mock", "respx", "syrupy", "paho-mqtt", "home-assistant-frontend"],
        {"packages/pytest-homeassistant": "pytest_homeassistant"},
        ["-m", "script.translations", "develop", "--all"]),
}
