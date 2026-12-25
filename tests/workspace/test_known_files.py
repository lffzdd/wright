"""The change journal reads a file again only when it may have changed, and never misses a change."""
import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from wright.application.workspace import known_files
from wright.application.workspace.journal import SessionChangeJournal

FILES = 12
needs_change_time = pytest.mark.skipif(os.name == "nt", reason="every file is read on Windows")


@pytest.fixture
def journal(tmp_path, monkeypatch):
    # Files made by this test count as old enough to trust; one test below undoes this.
    monkeypatch.setattr(known_files, "SETTLED_NS", -10**18)
    known_files._ROOTS.clear()
    root = tmp_path / "repo"
    (root / "sub").mkdir(parents=True)
    for number in range(FILES):
        (root / "sub" / f"{number}.txt").write_text(f"text {number}\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    created = SessionChangeJournal(SimpleNamespace(session_id="known", project_root=root, workspace_dir=root))
    created.ensure_baseline()
    yield created
    known_files._ROOTS.clear()


@pytest.fixture
def reads(journal, monkeypatch):
    seen = []
    original = SessionChangeJournal._read_path

    def reading(self, path):
        seen.append(path)
        return original(self, path)

    monkeypatch.setattr(SessionChangeJournal, "_read_path", reading)
    return seen


def _command(journal, change=lambda: None, call_id="call"):
    before = journal.capture()
    change()
    journal.commit_capture(before, call_id=call_id, tool_name="shell")


def _changes(journal):
    return {change["path"]: change for change in journal.projection()["changes"]}


@needs_change_time
def test_a_command_reads_only_the_files_it_changed(journal, reads):
    target = journal.execution_root / "sub" / "3.txt"
    _command(journal)
    assert reads == []
    _command(journal, lambda: target.write_text("other\n"))
    assert reads == ["sub/3.txt"]
    changed = _changes(journal)["sub/3.txt"]
    assert changed["can_revert"], changed["reason"]
    journal.revert(["sub/3.txt"], confirm=True)
    assert target.read_text() == "text 3\n"


def test_an_edit_that_keeps_size_and_modification_time_is_seen(journal):
    target = journal.execution_root / "sub" / "3.txt"
    old = target.stat()

    def same_looks():
        with target.open("r+") as handle:
            handle.write("TEXT")
        os.utime(target, ns=(old.st_atime_ns, old.st_mtime_ns))

    _command(journal, same_looks)
    assert set(_changes(journal)) == {"sub/3.txt"}


def test_replaced_removed_and_new_files_are_seen(journal):
    folder = journal.execution_root / "sub"

    def change():
        (folder / "new.txt").write_text("text 1\n")
        os.replace(folder / "new.txt", folder / "1.txt")  # the same bytes in another file
        (folder / "2.txt").unlink()
        (folder / "added.txt").write_text("added\n")

    _command(journal, change)
    kinds = {path: change["kind"] for path, change in _changes(journal).items()}
    assert kinds == {"sub/2.txt": "delete", "sub/added.txt": "add"}


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need a privilege on Windows")
def test_a_folder_turned_into_a_link_is_not_followed(journal, tmp_path):
    folder = journal.execution_root / "sub"

    def change():
        folder.rename(tmp_path / "outside")
        folder.symlink_to(tmp_path / "outside")

    before = journal.capture()
    change()
    after = journal._snapshot(before)
    assert all(after[f"sub/{number}.txt"].get("unsupported") for number in range(FILES))


def test_files_changed_a_moment_ago_are_read_again(journal, reads, monkeypatch):
    monkeypatch.setattr(known_files, "SETTLED_NS", 3_600 * 10**9)
    known_files._ROOTS.clear()
    journal.capture()
    reads.clear()
    journal.capture()
    assert len(reads) == FILES


def test_bytes_over_the_limit_are_read_again_so_undo_still_works(journal, reads, monkeypatch):
    monkeypatch.setattr(known_files, "MAX_KEPT_BYTES", 20)
    target = journal.execution_root / "sub" / "9.txt"
    _command(journal)
    assert sum(known.kept_bytes for known in known_files._ROOTS.values()) <= 20
    _command(journal, lambda: target.write_text("other\n"))
    changed = _changes(journal)["sub/9.txt"]
    assert changed["can_revert"], changed["reason"]
    journal.revert(["sub/9.txt"], confirm=True)
    assert target.read_text() == "text 9\n"


def test_an_edit_by_someone_else_between_two_scans_keeps_its_bytes(journal, monkeypatch):
    """The later scan knows the file already, but not from this command's first scan."""
    monkeypatch.setattr(known_files, "MAX_KEPT_BYTES", 0)
    target = journal.execution_root / "sub" / "4.txt"
    before = journal.capture()
    target.write_text("other\n")
    journal.capture()
    journal.commit_capture(before, call_id="call", tool_name="shell")
    assert _changes(journal)["sub/4.txt"]["can_revert"]


def test_directories_used_longest_ago_are_forgotten(monkeypatch, tmp_path):
    known_files._ROOTS.clear()
    for number in range(known_files.MAX_ROOTS + 3):
        known_files.scan(tmp_path / str(number), [], lambda path: {})
    assert len(known_files._ROOTS) == known_files.MAX_ROOTS
    assert tmp_path / "0" not in known_files._ROOTS
    known_files._ROOTS.clear()


def test_a_command_writes_the_journal_and_asks_for_the_head_a_fixed_number_of_times(journal, monkeypatch):
    calls = {"save": 0, "head": 0}
    for name, method in (("save", "_save"), ("head", "_git_head")):
        original = getattr(SessionChangeJournal, method)

        def counting(self, *args, _name=name, _original=original):
            calls[_name] += 1
            return _original(self, *args)
        monkeypatch.setattr(SessionChangeJournal, method, counting)

    def count(numbers):
        calls.update(save=0, head=0)
        _command(journal, lambda: [
            (journal.execution_root / "sub" / f"{number}.txt").write_text("changed\n") for number in numbers
        ])
        journal.projection()
        return dict(calls)

    assert count([0]) == count(range(1, FILES))
    assert calls["save"] == 1
    assert len(_changes(journal)) == FILES


def test_changes_recorded_before_a_failure_are_kept(journal, monkeypatch):
    original = SessionChangeJournal._store_blob

    def failing(self, data):
        if data == b"second\n":
            raise OSError("disk full")
        return original(self, data)

    monkeypatch.setattr(SessionChangeJournal, "_store_blob", failing)
    folder = journal.execution_root / "sub"
    with pytest.raises(OSError):
        _command(journal, lambda: [(folder / "0.txt").write_text("first\n"), (folder / "1.txt").write_text("second\n")])
    assert set(_changes(journal)) == {"sub/0.txt"}


@pytest.mark.parametrize("repository", [True, False])
def test_what_a_package_manager_installs_is_not_a_change(journal, repository):
    root = journal.execution_root
    if not repository:
        shutil.rmtree(root / ".git")

    def install():
        for path in ("node_modules/ms/index.js", "web/node_modules/ms/index.js", "sub/__pycache__/a.pyc", ".venv/bin/python",
                     "tools/env/pyvenv.cfg", "tools/env/lib/flask.py", "target/CACHEDIR.TAG", "target/debug/app.d", "tools/environment.py", "package.json"):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text("installed\n")

    _command(journal, install)
    assert set(_changes(journal)) == {"tools/environment.py", "package.json"}


def test_a_tracked_file_in_such_a_folder_is_still_a_change(journal):
    vendored = journal.execution_root / "node_modules" / "own.js"
    vendored.parent.mkdir()
    vendored.write_text("one\n")
    subprocess.run(["git", "-C", str(journal.execution_root), "add", "-f", "node_modules/own.js"], check=True)
    _command(journal, lambda: vendored.write_text("two\n"))
    assert "node_modules/own.js" in _changes(journal)
