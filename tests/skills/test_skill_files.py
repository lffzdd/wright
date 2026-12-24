"""The skill files a person manages: listing, reading, editing and removing them."""

from __future__ import annotations

import pytest

from wright.application.composition.settings import skill_switches
from wright.application.composition.stores import skill_store
from wright.application.workspace.skill_files import (
    SkillConflict,
    SkillFileError,
    delete_skill,
    get_skill,
    list_skills,
    save_skill,
)
from wright.core.paths import project_skills_dir, user_skills_dir

TEXT = """---
name: notes
description: Write notes.
license: MIT
argument-hint: "[topic]"
---

Be brief.
"""


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "project"
    path.mkdir()
    return path


def _put(directory, name, text):
    folder = directory / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    return folder


def _rows(root):
    listed = list_skills(root, skill_store(), skill_switches(root))
    return {(row["scope"], row["id"]): row for row in listed["skills"]}, listed["errors"]


def _get(root, name, scope):
    return get_skill(root, skill_store(), skill_switches(root), name, scope)


def test_every_source_is_listed_with_its_state(root):
    _put(project_skills_dir(root), "notes", TEXT)
    _put(user_skills_dir(), "notes", TEXT)
    skill_switches(root).set_enabled("review", False)
    rows, errors = _rows(root)
    assert not rows["project", "notes"]["shadowed"] and rows["user", "notes"]["shadowed"]
    assert rows["builtin", "commit"]["enabled"] and not rows["builtin", "review"]["enabled"]
    assert errors == []


def test_editing_keeps_what_the_page_does_not_know(root):
    _put(project_skills_dir(root), "notes", TEXT)
    shown = _get(root, "notes", "project")
    assert shown["text"] == TEXT
    changed = TEXT.replace("Be brief.", "Be precise.")
    saved = save_skill(
        root, skill_store(), "notes", scope="project", text=changed, expected_revision=shown["revision"])
    assert (project_skills_dir(root) / "notes" / "SKILL.md").read_text() == changed == saved["text"]


def test_a_change_made_meanwhile_is_not_overwritten(root):
    folder = _put(project_skills_dir(root), "notes", TEXT)
    revision = _get(root, "notes", "project")["revision"]
    (folder / "SKILL.md").write_text(TEXT + "By hand.\n")
    with pytest.raises(SkillConflict, match="changed on disk"):
        save_skill(root, skill_store(), "notes", scope="project", text=TEXT, expected_revision=revision)
    with pytest.raises(SkillConflict, match="already"):
        save_skill(root, skill_store(), "notes", scope="project", description="x", body="y")
    assert (folder / "SKILL.md").read_text().endswith("By hand.\n")


def test_a_skill_that_does_not_load_can_be_opened_and_repaired(root):
    _put(project_skills_dir(root), "notes", TEXT.replace("name: notes", "name: other"))
    rows, errors = _rows(root)
    assert "must match the directory name" in rows["project", "notes"]["error"] and errors == []
    shown = _get(root, "notes", "project")
    with pytest.raises(SkillFileError, match="description"):
        save_skill(root, skill_store(), "notes", scope="project", text="---\nname: notes\n---\nx",
                   expected_revision=shown["revision"])
    save_skill(root, skill_store(), "notes", scope="project", text=TEXT, expected_revision=shown["revision"])
    assert _rows(root)[0]["project", "notes"]["error"] == ""


def test_a_built_in_skill_can_be_read_and_replaced_but_not_changed(root):
    shown = _get(root, "commit", "builtin")
    with pytest.raises(SkillFileError, match="scope"):
        save_skill(root, skill_store(), "commit", scope="builtin", text=shown["text"])
    save_skill(root, skill_store(), "commit", scope="project", text=shown["text"])
    assert _rows(root)[0]["builtin", "commit"]["shadowed"]


def test_deleting_takes_the_files_of_the_skill_along(root):
    folder = _put(project_skills_dir(root), "notes", TEXT)
    (folder / "references").mkdir()
    (folder / "references" / "style.md").write_text("x")
    assert _get(root, "notes", "project")["files"] == ["references/style.md"]
    delete_skill(root, skill_store(), "notes", scope="project", confirm=True)
    assert not folder.exists() and _rows(root)[1] == []


@pytest.mark.parametrize("name", ["../notes", "a/b", "..", ""])
def test_a_name_stays_in_the_skill_folder(root, name):
    with pytest.raises(SkillFileError):
        delete_skill(root, skill_store(), name, scope="project", confirm=True)
    with pytest.raises(SkillFileError):
        _get(root, name, "project")


def test_a_linked_skill_is_not_deleted(root, tmp_path):
    target = _put(tmp_path / "elsewhere", "notes", TEXT)
    project_skills_dir(root).mkdir(parents=True)
    link = project_skills_dir(root) / "notes"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are not allowed here")
    with pytest.raises(SkillFileError):
        delete_skill(root, skill_store(), "notes", scope="project", confirm=True)
    assert (target / "SKILL.md").is_file()
