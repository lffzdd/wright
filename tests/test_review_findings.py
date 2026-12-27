"""A review hands in its findings as data, with what is needed to find each line again."""

import pytest

from tests.runtime_helpers import tool_runtime_for_session
from wright.application.workspace.modes import ASK_TOOLS
from wright.domain.model.session import Session
from wright.domain.protocol import encode_tools
from wright.infrastructure.tools.review_tools import report_findings_tool
from wright.interfaces.i18n import set_locale
from wright.interfaces.rendering.tool import result_outcome


@pytest.fixture
def report(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("def total(items):\n\n    return sum(items) / len(items)\n", encoding="utf-8")
    runtime = tool_runtime_for_session(Session.create("review", tmp_path), workspace_dir=tmp_path)

    def call(*findings):
        return report_findings_tool.call(
            {"findings": [{"severity": "medium", "title": "Wrong", "body": "Because.", **item} for item in findings]}, runtime)

    return call


def test_a_finding_carries_the_text_of_its_line_and_the_worst_comes_first(report, tmp_path):
    result = report(
        {"path": "src/a.py", "line": 1, "severity": "low"},
        {"path": str(tmp_path / "src" / "a.py"), "line": 3, "severity": "high", "title": "Fails\nfor []"},
    )
    first, second = result.display["findings"]
    assert (first["path"], first["line"], first["code"]) == ("src/a.py", 3, "return sum(items) / len(items)")
    assert first["title"] == "Fails for []" and second["severity"] == "low"
    assert "2 finding(s)" in result.data["note"] and "whole file" not in result.data["note"]


@pytest.mark.parametrize("place", [
    {"path": "src/a.py", "line": 2}, {"path": "src/a.py", "line": 99}, {"path": "gone.py", "line": 4}, {"path": "src", "line": 1},
])
def test_a_line_that_is_not_there_belongs_to_the_file_and_the_model_hears_of_it(report, place):
    result = report(place)
    assert result.ok and result.display["findings"][0]["line"] is None
    assert f"{place['path']}:{place['line']}" in result.data["note"]


def test_a_review_that_found_nothing(report):
    result = report()
    assert result.display == {"findings": []} and "found nothing" in result.data["note"]


def test_it_reads_only_the_files_it_names_and_works_in_ask_mode():
    access = report_findings_tool.describe_access({"findings": [{"path": "a.py"}, {"path": "a.py"}, {"path": "b.py"}]})
    assert access.operations == {"file_read"} and [target.value for target in access.targets] == ["a.py", "b.py"]
    assert report_findings_tool.describe_access({"findings": "nonsense"}).operations == {"internal_read"}
    assert report_findings_tool.name in ASK_TOOLS


def test_other_requests_pay_only_for_one_sentence():
    [schema], _ = encode_tools([report_findings_tool])
    assert schema["description"].endswith("list of changes.") and "severity" not in str(schema["parameters"])


def test_a_terminal_lists_them(report):
    set_locale("en")
    shown = result_outcome("report_findings", report({"path": "src/a.py", "line": 3, "severity": "high"}).to_dict())
    assert shown.summary == "1 finding" and shown.detail.plain == "[high] src/a.py:3\nWrong\nBecause."
    assert result_outcome("report_findings", report().to_dict()).summary == "nothing found"
