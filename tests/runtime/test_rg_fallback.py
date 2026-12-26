"""Computers without ripgrep can still search, with the same results."""

import shutil
import subprocess

import pytest

import wright.infrastructure.runtime.local as local
from tests.runtime_helpers import tool_runtime_for_session
from wright.domain.model.session import Session
from wright.infrastructure.tools.file.search import grep_files


@pytest.fixture(params=["git", "plain"])
def project(tmp_path, request):
    if request.param == "git":
        subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
        (tmp_path / ".gitignore").write_text("build/\n")
        (tmp_path / "build").mkdir()
        (tmp_path / "build" / "out.py").write_text("needle ignored\n")
    for name, text in {
        "a.py": "first\nNeedle one, needle two\r\n", "src/b.ts": "const x = 'néedle'; needle(1)\n",
        "src/deep/c.py": "a.b\naxb needle\n", ".hidden/d.py": "needle hidden\n", "with space.md": "needle\n",
        "data.json": '{"needle": 1}\n',
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(text.encode())
    (tmp_path / "blob.bin").write_bytes(b"\0\1needle\n")
    (tmp_path / "link.py").symlink_to(tmp_path / "a.py")
    return tmp_path


def _grep(project, monkeypatch, *, without_rg, **arguments):
    if without_rg:
        spawn = local._spawn_search

        def missing(argv):
            if argv[0] == "rg":
                raise FileNotFoundError("rg")
            return spawn(argv)

        monkeypatch.setattr(local, "_spawn_search", missing)
    session = Session.create("search", project)
    result = grep_files(runtime=tool_runtime_for_session(session, workspace_dir=project), **arguments)
    monkeypatch.undo()
    if not result.ok:
        return "error"
    found = sorted((m["path"], m.get("line", 0), m.get("column", 0), m.get("text", m.get("count"))) for m in result.data["matches"])
    # Files come in no particular order, so each is compared by itself.
    text = result.to_model_dict()["data"]["matches"] or ""
    return found, sorted(text.splitlines())


@pytest.mark.skipif(shutil.which("rg") is None, reason="compares with the real ripgrep")
@pytest.mark.parametrize("arguments", [
    {"pattern": "needle"},
    {"pattern": "needle", "case_sensitive": True},
    {"pattern": "a.b", "fixed_string": True},
    {"pattern": r"^\w+ needle$"},
    {"pattern": r"^(?!.*needle)\w"},
    {"pattern": "needle", "glob": "*.py"},
    {"pattern": "needle", "glob": "!*.py"},
    {"pattern": "needle", "glob": "*.{ts,md}"},
    {"pattern": "needle", "glob": "**/deep/*.py"},
    {"pattern": "needle", "glob": "[ab].*"},
    {"pattern": "needle", "path": "src"},
    {"pattern": "needle", "path": "build"},
    {"pattern": "NÉEDLE"},
    {"pattern": "needle\nneedle", "fixed_string": True},
    {"pattern": "needle", "path": ".hidden/d.py"},
    {"pattern": "nothing like this"},
    {"pattern": "("},
    {"pattern": "axb", "context": 1},
    {"pattern": "needle", "glob": "*.py", "context": 5},
    {"pattern": "needle", "files_only": True},
], ids=str)
def test_the_stand_in_finds_what_ripgrep_finds(project, monkeypatch, arguments):
    expected = _grep(project, monkeypatch, without_rg=False, **arguments)
    if expected != "error":
        # ripgrep reports matches in binary files it is given by name; the stand-in skips them.
        matches, lines = expected
        expected = [match for match in matches if match[0] != "blob.bin"], lines
    assert _grep(project, monkeypatch, without_rg=True, **arguments) == expected


def test_search_works_without_ripgrep(project, monkeypatch):
    found, _text = _grep(project, monkeypatch, without_rg=True, pattern="needle", glob="*.py")
    assert [match[:2] for match in found] == [("a.py", 2), ("a.py", 2), ("src/deep/c.py", 2)]


def test_a_runaway_pattern_is_stopped_by_the_time_limit(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("a" * 40 + "b\n")
    backend = local.LocalExecutionBackend(tmp_path, lambda: tmp_path)
    monkeypatch.setattr(local, "_start_rg", lambda argv, _spawn=local._spawn_search: _spawn(
        [local.sys.executable, "-I", str(local.Path(local.__file__).with_name("rg_fallback.py")), *argv[1:]]))
    with pytest.raises(TimeoutError):
        list(backend.search_files([backend.resolve_path("a.txt")], "(a+)+$", deadline=local.time.monotonic() + 1))
