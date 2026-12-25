"""Resources become tools of the server that has them; prompts become commands for the person."""

import json

import pytest

from tests.mcp_servers.helpers import call, local, rows, running
from tests.mcp_servers.test_session import _service
from wright.application.session.service import SessionServiceError
from wright.domain.model.mcp import (
    mcp_prompt_arguments,
    mcp_prompt_command,
    mcp_prompt_usage,
)
from wright.interfaces.command_names import mcp_prompt_commands
from wright.interfaces.commands import mcp_text
from wright.interfaces.i18n import error_text
from wright.interfaces.tui.slash import SlashCompletion


def _access(manager, tool, **arguments):
    found = {item.name: item for item in manager.tools()}[f"mcp__s__{tool}"]
    return found.access_descriptor(arguments).operations


def test_resources_are_listed_and_read():
    with running(local("s", "--offers")) as manager:
        # Until the server named an address, asking for it could carry anything out.
        assert _access(manager, "read_resource", uri="notes://plan") == {"external_unknown"}
        listing = json.loads(call(manager, "s__list_resources").data["content"])
        assert [item["uri"] for item in listing["resources"]] == ["notes://plan", "notes://logo"]
        assert listing["templates"][0]["uriTemplate"] == "notes://{name}"
        assert _access(manager, "list_resources") == _access(manager, "read_resource", uri="notes://plan") == {"internal_read"}
        assert _access(manager, "read_resource", uri="notes://other") == {"external_unknown"}

        assert call(manager, "s__read_resource", {"uri": "notes://plan"}).data["content"] == "text of notes://plan"
        assert call(manager, "s__read_resource", {"uri": "notes://logo"}).content[0]["type"] == "image"
        assert rows(manager)["s"]["tools"][-2:] == ["mcp__s__list_resources", "mcp__s__read_resource"]


def test_a_server_without_resources_or_with_such_tools_of_its_own_gets_none():
    with running(local("s"), local("own", "--offers", "--tools", "read_resource")) as manager:
        names = [tool.name for tool in manager.tools()]
        assert "mcp__s__list_resources" not in names
        assert [name for name in names if name.startswith("mcp__own__")] == ["mcp__own__read_resource"]


def test_a_server_that_knows_no_tools_is_connected():
    with running(local("s", "--offers", "--no-tools")) as manager:
        row = rows(manager)["s"]
        assert row["status"] == "connected" and len(row["tools"]) == 2 and len(row["prompts"]) == 2


def test_a_prompt_is_filled_in_by_the_server_without_its_credentials():
    with running(local("s", "--offers", env={"FIXTURE_TOKEN": "very-secret-value"})) as manager:
        prompt = rows(manager)["s"]["prompts"][0]
        assert prompt["command"] == "/mcp__s__code_review"
        assert mcp_prompt_usage(prompt) == "/mcp__s__code_review CHANGE [FOCUS]"
        text = manager.get_prompt("s", "Code review", {"change": "42"})
        assert text == "Code review [('change', '42')] [redacted]"
        with pytest.raises(ValueError):
            manager.get_prompt("s", "Code review", {"change": 42})


def test_a_typed_prompt_is_sent_with_its_text():
    with running(local("s", "--offers")) as manager:
        service, runtime = _service(manager)
        assert service._with_mcp_prompt("/mcp__S__Code_review 42") == (
            "/mcp__S__Code_review 42\n\nCode review [('change', '42')]"
        )
        assert service._with_mcp_prompt("/mcp__s__other 42") == "/mcp__s__other 42"
        with pytest.raises(SessionServiceError, match="needs: change") as failed:
            service.submit("/mcp__s__code_review")
        assert "/mcp__s__code_review CHANGE [FOCUS]" in error_text(failed.value)
        assert "/mcp__s__plain" in mcp_text(service.mcp_servers())

        completion = SlashCompletion()
        completion.update("/mcp__s__co", prompts=mcp_prompt_commands(service.mcp_servers()))
        # It needs an argument, so Enter only completes it.
        assert completion.accept("/mcp__s__co") == ("/mcp__s__code_review ", False)

        runtime.session_state.disabled_mcp_servers.append("s")
        assert service.mcp_servers()[0]["prompts"] == []


@pytest.mark.parametrize("text, expected", [
    ("", {}),
    ("42", {"a": "42"}),
    ("42 the error paths", {"a": "42", "b": "the error paths"}),
    ('"two words" b', {"a": "two words", "b": "b"}),
    ("b=x 42", {"a": "42", "b": "x"}),
    ("c=x don't stop", {"a": "c=x", "b": "don't stop"}),
])
def test_words_after_the_command_become_arguments(text, expected):
    assert mcp_prompt_arguments(text, ["a", "b"]) == expected


def test_a_command_has_no_spaces():
    assert mcp_prompt_command("My server", "a/b c") == "/mcp__my_server__a_b_c"
