from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from wright import __version__
from wright.application.settings.updates import UpdateError
from wright.common.errors import coded
from wright.interfaces.cli import update

ROOT = Path(__file__).resolve().parents[1]


class Updates:
    def __init__(self, **found):
        self.found, self.done = found, []

    def check(self):
        return {"current": "1.0", "latest": None, "available": False, "url": None, "notes": "", "previous": "", **self.found}

    def update(self, version=""):
        self.done.append(version)
        return "2.0"

    def back(self):
        raise coded(UpdateError("none"), "error.update_no_previous")


@pytest.fixture
def run(monkeypatch, capsys):
    monkeypatch.setattr(update, "resident", lambda: None)

    def run(updates, *arguments):
        monkeypatch.setattr(update, "updates", lambda: updates)
        code = update.run_update_command(list(arguments))
        return code, capsys.readouterr()

    return run


def test_check_says_what_is_new_without_installing(run):
    updates = Updates(latest="2.0", available=True, url="https://x/2", notes="- Faster\n")
    code, said = run(updates, "--check")
    assert code == 0 and "2.0" in said.out and "- Faster" in said.out and "https://x/2" in said.out
    assert updates.done == []


def test_update_and_a_way_back_that_is_missing(run):
    updates = Updates()
    assert run(updates, "2.0")[0] == 0 and updates.done == ["2.0"]
    code, said = run(updates, "--back")
    assert code == 1 and said.err.strip()


def test_the_release_notes_are_those_of_the_version_in_the_code(monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts/release_notes.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert script.notes("1.1", "# C\n\n## 1.10\n\nten\n\n## 1.1\n\n- one\n\n## 1.0\n\nold\n") == "- one"
    monkeypatch.setattr("sys.argv", ["release_notes.py", __version__])
    script.main()
    assert capsys.readouterr().out.strip(), "the changelog has the version that is in the code"
    monkeypatch.setattr("sys.argv", ["release_notes.py", "0.0.1"])
    with pytest.raises(SystemExit, match=r"not 0\.0\.1"):
        script.main()
