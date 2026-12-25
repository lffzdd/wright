"""Jupyter notebooks: reading them as cells and changing one cell at a time."""

from __future__ import annotations

import base64
import json

import pytest

from tests.runtime_helpers import tool_runtime_for_session
from tests.test_attachments import _png_bytes
from wright.application.execution.services import RuntimeServices
from wright.domain.model.session import Session
from wright.domain.model.tool_names import names_tool
from wright.domain.policy import PermissionRule
from wright.domain.policy.permission.settings import MatchContext
from wright.infrastructure.storage.artifacts import ArtifactStore
from wright.infrastructure.tools.file import (
    edit_file,
    edit_notebook,
    read_file,
    write_file,
)


def _code(name, source, outputs=(), count=1):
    return {"cell_type": "code", "execution_count": count, "id": name, "metadata": {}, "outputs": list(outputs),
            "source": source.splitlines(keepends=True)}


def _document():
    image = {"output_type": "display_data", "metadata": {}, "data": {
        "image/png": base64.b64encode(_png_bytes(size=(24, 12))).decode(), "text/plain": ["<Figure>"]}}
    printed = {"output_type": "stream", "name": "stdout", "text": ["10%\r50%\r100%\n", "\x1b[31mdone\x1b[0m\n"]}
    failed = {"output_type": "error", "ename": "ValueError", "evalue": "no", "traceback": []}
    return {
        "cells": [
            {"cell_type": "markdown", "id": "intro", "metadata": {}, "source": ["# 标题\n", "body"]},
            _code("load", "import x\nx.load()", [printed]),
            _code("plot", "x.plot()", [image, failed], 2),
        ],
        "metadata": {"language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5,
    }


def _save(path, document=None, **layout):
    text = json.dumps(document or _document(), **{"indent": 1, "ensure_ascii": False, **layout}) + "\n"
    path.write_text(text, encoding="utf-8", newline="")
    return text


@pytest.fixture
def runtime(tmp_path):
    return tool_runtime_for_session(
        Session.create("notebook", tmp_path), services=RuntimeServices(artifact_store=ArtifactStore(tmp_path / "artifacts")),
        workspace_dir=tmp_path, tool_call_id="call",
    )


def test_read_shows_cells_with_their_outputs(tmp_path, runtime):
    _save(tmp_path / "a.ipynb")
    result = read_file("a.ipynb", runtime=runtime)
    assert result.ok, result.err
    text = result.data["content"]
    assert '<cell number="1" id="intro" type="markdown">\n# 标题\nbody\n</cell>' in text
    assert '<cell number="2" id="load" type="code" run="1">' in text
    assert "<output>\n100%\ndone\n</output>" in text
    assert "[image 24x12]\nValueError: no" in text and "iVBOR" not in text
    assert (result.data["language"], result.data["cell_count"], result.data["truncated"]) == ("python", 3, False)
    assert [ref.media_type for ref in result.artifacts] == ["image/png"]
    assert "notebook_edit" in result.data["note"]


def test_a_long_notebook_is_read_in_parts(tmp_path, runtime):
    document = _document()
    document["cells"] = [_code(f"c{index}", "x" * 300) for index in range(6)]
    _save(tmp_path / "a.ipynb", document)
    first = read_file("a.ipynb", max_chars=1000, runtime=runtime).data
    assert first["truncated"] and first["pages"] == "1-2" and first["next_pages"] == "3-6"
    rest = read_file("a.ipynb", pages="3-6", runtime=runtime).data
    assert not rest["truncated"] and 'id="c5"' in rest["content"] and "next_pages" not in rest
    # A part is no ground for replacing the whole file.
    assert not write_file("a.ipynb", "{}", runtime=runtime).ok
    assert "cut short" in read_file("a.ipynb", max_chars=100, runtime=runtime).data["content"]


@pytest.mark.parametrize("layout", [
    {}, {"indent": 2}, {"indent": None}, {"indent": None, "separators": (",", ":")}, {"ensure_ascii": True}, {"indent": "\t"},
])
def test_only_the_cell_changes_in_the_file(tmp_path, runtime, layout):
    path = tmp_path / "a.ipynb"
    before = _save(path, **layout)
    read_file("a.ipynb", runtime=runtime)
    result = edit_notebook("a.ipynb", "intro", "# 标题\nnew", runtime=runtime)
    assert result.ok, result.err
    assert path.read_text(encoding="utf-8") == before.replace('"body"', '"new"')
    assert "-body" in result.display["diff"] and "+new" in result.display["diff"]
    assert "No newline" not in result.display["diff"]


def test_new_code_loses_the_old_results(tmp_path, runtime):
    path = tmp_path / "a.ipynb"
    _save(path)
    read_file("a.ipynb", runtime=runtime)
    assert edit_notebook("a.ipynb", "load", "y = 1", runtime=runtime).ok
    assert edit_notebook("a.ipynb", "#3", "Now text", cell_type="markdown", runtime=runtime).ok
    _, load, plot = json.loads(path.read_text(encoding="utf-8"))["cells"]
    assert (load["source"], load["outputs"], load["execution_count"]) == (["y = 1"], [], None)
    assert plot == {"cell_type": "markdown", "id": "plot", "metadata": {}, "source": ["Now text"]}


def test_cells_are_inserted_and_deleted(tmp_path, runtime):
    path = tmp_path / "a.ipynb"
    _save(path)
    read_file("a.ipynb", runtime=runtime)
    after = edit_notebook("a.ipynb", "intro", "a = 1", edit_mode="insert", runtime=runtime)
    top = edit_notebook("a.ipynb", None, "Top", cell_type="markdown", edit_mode="insert", runtime=runtime)
    assert edit_notebook("a.ipynb", "plot", edit_mode="delete", runtime=runtime).data["cell_count"] == 4
    cells = json.loads(path.read_text(encoding="utf-8"))["cells"]
    assert [cell["id"] for cell in cells] == [top.data["cell_id"], "intro", after.data["cell_id"], "load"]
    assert cells[2]["cell_type"] == "code" and cells[2]["outputs"] == []


def test_an_older_notebook_gets_no_ids(tmp_path, runtime):
    document = _document()
    document["nbformat_minor"] = 4
    for cell in document["cells"]:
        del cell["id"]
    _save(tmp_path / "a.ipynb", document)
    assert 'id="#2"' in read_file("a.ipynb", runtime=runtime).data["content"]
    assert edit_notebook("a.ipynb", "#1", "z", edit_mode="insert", runtime=runtime).data["cell_id"] == "#2"
    assert all("id" not in cell for cell in json.loads((tmp_path / "a.ipynb").read_text(encoding="utf-8"))["cells"])


def test_what_cannot_be_done_leaves_the_file_alone(tmp_path, runtime):
    path = tmp_path / "a.ipynb"
    before = _save(path)
    assert "read this path first" in edit_notebook("a.ipynb", "load", "x", runtime=runtime).err
    read_file("a.ipynb", runtime=runtime)
    for arguments, reason in (
        ({"cell_id": "gone", "new_source": "x"}, "no cell gone; the notebook has 3 cells: intro, load, plot"),
        ({"cell_id": "new", "new_source": "x", "edit_mode": "insert"}, "the cell the new one goes after"),
        ({"cell_id": "#9", "new_source": "x"}, "no cell #9"),
        ({"new_source": "x"}, "cell_id is required"),
        ({"cell_id": "load"}, "new_source is required"),
        ({"cell_id": "load", "new_source": "x", "edit_mode": "move"}, "edit_mode must be"),
        ({"cell_id": "load", "new_source": "import x\nx.load()"}, "already has"),
    ):
        assert reason in edit_notebook("a.ipynb", **arguments, runtime=runtime).err
    assert "notebook_edit" in edit_file("a.ipynb", "x.load()\nprint", "y", runtime=runtime).err
    assert "nothing was written" in edit_file("a.ipynb", '"nbformat": 4,', "", runtime=runtime).err
    assert path.read_text(encoding="utf-8") == before


def test_a_damaged_notebook_is_read_and_mended_as_text(tmp_path, runtime):
    (tmp_path / "a.ipynb").write_text('{"cells": [}\n', encoding="utf-8")
    assert read_file("a.ipynb", runtime=runtime).data["content"].startswith("1|")
    assert "change it with edit" in edit_notebook("a.ipynb", "a", "x", runtime=runtime).err
    assert edit_file("a.ipynb", "[}", "[]}", runtime=runtime).ok


def test_rules_for_edit_hold_for_notebooks():
    context = MatchContext(files=(("/p/secret/a.ipynb", "file_write"),), session_origin="/p")
    rule = PermissionRule.parse("edit(secret/**)", effect="deny")
    assert rule.matches("notebook_edit", "secret/a.ipynb", effect="deny", context=context)
    assert not PermissionRule.parse("notebook_edit", effect="deny").matches("edit", "a.py", effect="deny")
    assert names_tool("edit", "notebook_edit") and not names_tool("write", "notebook_edit")
