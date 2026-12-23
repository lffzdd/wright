"""The coding evaluation must read test results correctly and grade with the commit's tests."""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import coding_eval
from coding_projects import PROJECTS

TASKS = [(name, task) for name, path in coding_eval.TASKS.items() for task in json.loads(path.read_text(encoding="utf-8"))]


def test_tasks_are_complete_and_do_not_name_the_files():
    ids = [task["id"] for _, task in TASKS]
    assert len(ids) == len(set(ids))
    for name, task in TASKS:
        assert task["targets"] and task["files"], task["id"]
        assert not set(task["targets"]) & set(task.get("ignore", ())), task["id"]
        if name in {"frontend", "large"}:
            assert task["repo"] in PROJECTS, task["id"]
            for file in task["files"]:
                assert Path(file).name not in task["task"], task["id"]


def test_vitest_report(tmp_path):
    project = PROJECTS["vuejs/core"]
    assert project.results("", tmp_path) == {}
    report = tmp_path / ".eval" / "report.json"
    report.parent.mkdir()

    def test(title, status):
        return {"fullName": title, "status": status}

    report.write_text(json.dumps({"testResults": [
        {"name": str(tmp_path / "a.spec.ts"), "status": "failed", "assertionResults": [
            test("one", "passed"), test("two", "failed"), test("skipped", "pending"),
            test("twice", "failed"), test("twice", "passed")]},
        {"name": str(tmp_path / "broken.spec.ts"), "status": "failed", "assertionResults": []},
    ]}))
    assert project.results("", tmp_path) == {
        "a.spec.ts > one": "PASSED", "a.spec.ts > two": "FAILED", "a.spec.ts > twice": "FAILED", "broken.spec.ts": "FAILED"}


def test_go_events(tmp_path):
    def event(action, package, test=None):
        return json.dumps({"Action": action, "Package": package, **({"Test": test} if test else {})})

    output = "\n".join([
        event("run", "p/a", "TestX"), event("pass", "p/a", "TestX/sub_case"), event("fail", "p/a", "TestX"),
        event("skip", "p/a", "TestY"), event("fail", "p/a"), "not json", event("fail", "p/b"), event("pass", "p/c")])
    assert PROJECTS["kubernetes/kubernetes"].results(output, tmp_path) == {
        "p/a TestX/sub_case": "PASSED", "p/a TestX": "FAILED", "p/b": "FAILED"}


@pytest.mark.skipif(sys.platform == "win32", reason="process groups")
def test_a_timeout_ends_what_the_tests_started(tmp_path):
    late = tmp_path / "late"
    started = time.monotonic()
    assert coding_eval._test(["/bin/sh", "-c", f"(sleep 2; touch {late}) & sleep 60"], tmp_path, {"PATH": "/usr/bin:/bin"}, 1) is None
    assert time.monotonic() - started < 20
    time.sleep(1.5)
    assert not late.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="needs tar and Unix paths")
def test_grading_uses_the_tests_of_the_commit(tmp_path, monkeypatch):
    """Changes of the run to tests are undone, its changes to the code stay."""
    upstream, work = tmp_path / "upstream", tmp_path / "work"

    def write(root, files):
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)

    upstream.mkdir()
    write(upstream, {"src/a.ts": "old", "src/a.test.ts": "old test", "src/b.test.ts": "b"})
    coding_eval._start(upstream)
    write(upstream, {"src/a.ts": "fixed", "src/a.test.ts": "new test"})
    coding_eval._git(upstream, "commit", "-qam", "fix")
    fix = subprocess.run(["git", "rev-parse", "HEAD"], cwd=upstream, capture_output=True, text=True).stdout.strip()
    monkeypatch.setattr(coding_eval, "_repo", lambda task: upstream)

    work.mkdir()
    write(work, {"src/a.ts": "old", "src/a.test.ts": "old test", "src/b.test.ts": "b"})
    coding_eval._start(work)
    write(work, {"src/a.ts": "mine", "src/a.test.ts": "weakened", "src/c.test.ts": "added"})
    (work / "src/b.test.ts").unlink()
    coding_eval._git(work, "add", "-A")
    coding_eval._git(work, "commit", "-qm", "against the rules")

    coding_eval._restore_tests({"fix": fix}, work)
    assert {path.name: path.read_text() for path in (work / "src").iterdir()} == {
        "a.ts": "mine", "a.test.ts": "new test", "b.test.ts": "b"}
