"""Trying again while a file is in use, as Windows needs it."""

import pytest

from wright.core import open_files
from wright.core.open_files import once_free


def _refused(times, code):
    left = [times]

    def change():
        if left[0]:
            left[0] -= 1
            error = PermissionError(13, "in use")
            error.winerror = code
            raise error
        return "done"

    return change


@pytest.mark.parametrize("code", [5, 32, None])
def test_what_is_in_use_on_windows_is_tried_again(monkeypatch, code):
    monkeypatch.setattr(open_files, "_WINDOWS", True)
    assert once_free(_refused(2, code)) == "done"


def test_what_is_not_permitted_elsewhere_is_told_at_once(monkeypatch):
    monkeypatch.setattr(open_files, "_WINDOWS", False)
    with pytest.raises(PermissionError):
        once_free(_refused(1, None))
