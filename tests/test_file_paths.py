"""Where a relative path leads after a command changed the working directory."""

from __future__ import annotations

import pytest

from tests.runtime_helpers import tool_runtime_for_session
from wright.domain.model.session import Session
from wright.infrastructure.tools.file.edit import edit_file
from wright.infrastructure.tools.file.read import read_file
from wright.infrastructure.tools.file.search import (
    glob_files,
    grep_files,
)
from wright.infrastructure.tools.file.write import write_file


@pytest.fixture
def project(tmp_path):
    (tmp_path / "packages/web/src").mkdir(parents=True)
    (tmp_path / "packages/web/src/a.ts").write_text("const a = 1\n")
    (tmp_path / "packages/api").mkdir()
    (tmp_path / "src").mkdir()
    (tmp_path / "src/main.py").write_text("main = 1\n")
    return tmp_path


@pytest.fixture
def inside(project):
    session = Session.create("paths", project)
    session.set_cwd(project / "packages/web")
    return tool_runtime_for_session(session, workspace_dir=project)


def test_a_path_as_results_show_it_works_in_a_folder_below(project, inside):
    shown = grep_files("const", runtime=inside).data["matches"][0]["path"]
    assert shown == "packages/web/src/a.ts"
    assert "const a" in read_file(shown, runtime=inside).data["content"]
    assert "const a" in grep_files("const", path="src/a.ts", runtime=inside).data["matches"][0]["text"]
    assert edit_file(shown, "1", "2", runtime=inside).ok
    assert glob_files(directory="packages", runtime=inside).data["matches"][0]["path"] == "packages/api"
    assert write_file("packages/api/new.ts", "x\n", runtime=inside).ok
    assert (project / "packages/api/new.ts").exists() and not (project / "packages/web/packages").exists()


def test_a_new_file_stays_in_the_folder_the_model_is_in(project, inside):
    assert write_file("lib/new.ts", "x\n", runtime=inside).ok
    assert write_file("./packages/own.ts", "x\n", runtime=inside).ok
    assert (project / "packages/web/lib/new.ts").exists() and (project / "packages/web/packages/own.ts").exists()
    # Now there is such a folder here, so the name means this one.
    assert write_file("packages/two.ts", "x\n", runtime=inside).ok
    assert (project / "packages/web/packages/two.ts").exists()


def test_a_missing_file_says_where_it_was_looked_for(project, inside):
    here = project.resolve() / "packages/web/src"
    for failed in (read_file("src/main.py", runtime=inside), edit_file("src/main.py", "1", "2", runtime=inside)):
        assert failed.err == f"Not a file: {here / 'main.py'} does not exist. Did you mean src/main.py?"
    assert grep_files("x", path="lib", runtime=inside).err.endswith(f"{here.parent / 'lib'} does not exist.")
    assert read_file("src", runtime=inside).err == f"Not a file: {here} is a directory."
    assert glob_files(directory="src/a.ts", runtime=inside).err == f"Not a directory: {here / 'a.ts'} is a file."


def test_a_search_without_a_match_says_where_it_looked(project, inside):
    looked = f"Nothing matches below {project.resolve() / 'packages/web'}, where this search started."
    assert glob_files("packages/web/**/*.ts", runtime=inside).data["note"] == looked
    assert grep_files("main", runtime=inside).data["note"] == looked
    assert "note" not in glob_files("**/*.ts", runtime=inside).data
