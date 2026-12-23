import os

import pytest

from wright.core.remove_tree import remove_tree


def test_read_only_files_and_folders_go_too(tmp_path):
    root = tmp_path / "root"
    (root / "locked").mkdir(parents=True)
    (root / "locked" / "object").write_text("x")
    (root / "locked" / "object").chmod(0o400)
    (root / "locked").chmod(0o500)
    remove_tree(root)
    assert not root.exists()
    remove_tree(root)  # Nothing there is fine.


def test_what_a_link_points_to_stays_as_it_is(tmp_path):
    kept = tmp_path / "kept"
    kept.write_text("x")
    kept.chmod(0o400)
    root = tmp_path / "root"
    root.mkdir()
    try:
        (root / "link").symlink_to(kept)
    except OSError:
        pytest.skip("links are not available")
    root.chmod(0o500)
    remove_tree(root)
    assert not root.exists() and kept.read_text() == "x"
    if os.name != "nt":
        assert kept.stat().st_mode & 0o777 == 0o400
