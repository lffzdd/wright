"""Replacing a file must not lose its old contents when the write fails."""

import errno
import os
import sys

import pytest

from wright.infrastructure.runtime.local import LocalExecutionBackend


@pytest.fixture
def backend(tmp_path):
    return LocalExecutionBackend(tmp_path, lambda: tmp_path)


def _write(backend, path, text):
    backend.write_text(backend.resolve_path(str(path)), text, encoding="utf-8")


def test_a_failed_write_keeps_the_old_contents(tmp_path, backend, monkeypatch):
    target = tmp_path / "work.py"
    target.write_text("hours of work\n")

    def full(descriptor, _data):
        os.close(descriptor)  # as the real one does; Windows does not delete an open file
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("wright.infrastructure.runtime.local._write_all", full)
    with pytest.raises(OSError, match="No space left"):
        _write(backend, target, "new\n")
    assert target.read_text() == "hours of work\n"
    assert os.listdir(tmp_path) == ["work.py"]


def test_a_leftover_that_cannot_be_deleted_does_not_hide_the_real_error(tmp_path, backend, monkeypatch):
    target = tmp_path / "work.py"
    target.write_text("hours of work\n")

    def full(descriptor, _data):
        os.close(descriptor)
        raise OSError(errno.ENOSPC, "No space left on device")

    def busy(*_args, **_options):
        raise PermissionError(errno.EACCES, "used by another process")

    monkeypatch.setattr("wright.infrastructure.runtime.local._write_all", full)
    monkeypatch.setattr("wright.infrastructure.runtime.local.os.unlink", busy)
    with pytest.raises(OSError, match="No space left"):
        _write(backend, target, "new\n")
    assert target.read_text() == "hours of work\n"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes and links")
def test_mode_links_and_unwritable_folders_are_respected(tmp_path, backend):
    script = tmp_path / "run.sh"
    script.write_text("old\n")
    script.chmod(0o751)
    _write(backend, script, "new\n")
    assert (script.read_text(), script.stat().st_mode & 0o777) == ("new\n", 0o751)

    # Both names of a hard link go on naming the same file.
    os.link(script, tmp_path / "second")
    _write(backend, script, "both\n")
    assert (tmp_path / "second").read_text() == "both\n"

    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "file").write_text("old\n")
    folder.chmod(0o555)
    try:
        _write(backend, folder / "file", "new\n")
        assert (folder / "file").read_text() == "new\n"
    finally:
        folder.chmod(0o755)

    script.chmod(0o444)
    with pytest.raises(PermissionError):
        _write(backend, script, "read-only\n")
    assert script.read_text() == "both\n"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_a_read_only_file_is_not_replaced(tmp_path, backend):
    target = tmp_path / "locked"
    target.write_text("old\n")
    target.chmod(0o444)
    with pytest.raises(PermissionError):
        _write(backend, target, "new\n")
    assert target.read_text() == "old\n"
