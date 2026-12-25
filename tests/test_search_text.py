"""What the model reads of a search: the facts once, as text. Interfaces keep the structured data."""

import json
import os

import pytest

from tests.runtime_helpers import tool_runtime_for_session
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolResult
from wright.domain.model.tool_runtime import LastRequest
from wright.infrastructure.tools.file.search import (
    glob_files,
    grep_files,
    list_directory,
)


@pytest.fixture
def runtime(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("import os\n\ndef load():\n    return os.name, os.sep\n\nx = 1\n")
    (tmp_path / "src" / "b.py").write_text("print('os')\n")
    return tool_runtime_for_session(Session.create("search", tmp_path), workspace_dir=tmp_path)


def _seen(result):
    return result.to_model_dict()["data"]


def test_the_path_of_a_match_is_written_once(runtime):
    result = grep_files(r"\bos\b", path="src/a.py", runtime=runtime)
    assert _seen(result)["matches"] == "src/a.py\n1: import os\n4:     return os.name, os.sep"
    assert [(item["line"], item["column"]) for item in result.data["matches"]] == [(1, 8), (4, 12), (4, 21)]


def test_lines_around_a_match_are_marked_and_are_no_matches(runtime):
    result = grep_files("return", context=1, runtime=runtime)
    assert _seen(result)["matches"] == "src/a.py\n3- def load():\n4:     return os.name, os.sep\n5- "
    assert len(result.data["matches"]) == 1


def test_the_last_match_allowed_keeps_the_lines_after_it(runtime):
    result = grep_files("import|x = 1", path="src/a.py", context=1, max_results=1, runtime=runtime)
    assert _seen(result)["matches"] == "src/a.py\n1: import os\n2- "
    assert result.data["truncated"] and "first 1 match" in result.data["note"]


def test_files_only_counts_lines_and_ignores_the_limit_of_matches(runtime):
    result = grep_files("os", files_only=True, runtime=runtime)
    assert _seen(result)["matches"] == "src/a.py: 2\nsrc/b.py: 1"
    cut = grep_files("os", files_only=True, max_results=1, runtime=runtime)
    assert _seen(cut)["matches"] == "src/a.py: 2" and "2 files match" in cut.data["note"]


def test_paths_are_listed_one_per_line(runtime):
    assert _seen(glob_files("src{,/**}", runtime=runtime))["matches"] == "src/\nsrc/a.py\nsrc/b.py"
    assert _seen(list_directory("src", runtime=runtime))["entries"].splitlines()[1] == "src/b.py (12 bytes)"


def test_a_search_leaves_room_in_a_small_context_window(tmp_path, runtime):
    (tmp_path / "long.txt").write_text("needle in a line of some length\n" * 400)
    runtime.last_request = LastRequest(frozenset(), 500)
    result = grep_files("needle", max_results=400, runtime=runtime)
    assert result.data["truncated"] and len(json.dumps(result.to_model_dict())) < 3_000


def test_empty_fields_are_left_out_for_the_model_only():
    result = ToolResult.success("done")
    assert result.to_model_dict() == {"ok": True, "data": "done"}
    assert result.to_dict()["artifacts"] == []


def test_far_apart_matches_in_one_long_line_are_both_shown(tmp_path, runtime):
    (tmp_path / "bundle.js").write_text("FIRST_HIT;" + "a" * 1_000 + ";SECOND_HIT;x;SECOND_HIT\n")
    seen = _seen(grep_files("FIRST_HIT|SECOND_HIT", path="bundle.js", runtime=runtime))["matches"]
    assert "FIRST_HIT" in seen and "SECOND_HIT" in seen
    assert len(seen.splitlines()) == 3  # the two neighbours share one excerpt


def test_files_only_leaves_room_in_a_small_context_window(tmp_path, runtime):
    folder = tmp_path / ("deep_folder_name_" * 8)
    folder.mkdir()
    for number in range(100):
        (folder / f"file_{number:03}.txt").write_text("needle\n")
    runtime.last_request = LastRequest(frozenset(), 500)
    result = grep_files("needle", files_only=True, runtime=runtime)
    assert result.data["truncated"] and "100 files match" in result.data["note"]
    assert 0 < len(_seen(result)["matches"]) <= 1_500


@pytest.mark.skipif(os.name == "nt", reason="links need a privilege on Windows")
def test_a_link_is_listed_under_its_own_name(tmp_path, runtime):
    (tmp_path / "AGENTS.md").write_text("rules\n")
    (tmp_path / "CLAUDE.md").symlink_to("AGENTS.md")
    (tmp_path / "lib").symlink_to("src")
    listed = list_directory(".", runtime=runtime)
    shown = [line for line in _seen(listed)["entries"].splitlines() if not line.startswith("wright-state")]
    assert shown == ["AGENTS.md (6 bytes)", "CLAUDE.md -> AGENTS.md", "lib/ -> src", "src/"]
    assert {"AGENTS.md", "CLAUDE.md", "lib", "src"} <= {item["name"] for item in listed.data["entries"]}
    assert _seen(glob_files("CLAUDE.md", runtime=runtime))["matches"] == "CLAUDE.md -> AGENTS.md"
    assert _seen(glob_files("*.md", runtime=runtime))["matches"] == "AGENTS.md"  # found once, under its real name


@pytest.mark.skipif(os.name == "nt", reason="links need a privilege on Windows")
def test_a_link_out_of_the_project_stays_unlisted(tmp_path_factory, tmp_path, runtime):
    outside = tmp_path_factory.mktemp("outside") / "note.txt"
    outside.write_text("x")
    (tmp_path / "note").symlink_to(outside)
    assert "note" not in str(_seen(list_directory(".", runtime=runtime))["entries"])
