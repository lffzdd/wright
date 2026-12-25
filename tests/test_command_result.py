"""What the model reads of a command's result. Interfaces keep all fields."""

from wright.application.command.sandbox_denial import network_denial_message
from wright.domain.model.command import CommandOutcome
from wright.infrastructure.tools.command.command import _project
from wright.interfaces.oneshot import RefusingHub

WHOLE = {"returncode": 1, "output": "no\n", "offset": 0, "next_offset": None, "truncated": False,
         "storage_truncated": False, "cwd": "."}


def test_fields_about_paging_are_left_out_when_the_output_is_whole():
    result = _project(CommandOutcome(True, data=WHOLE))
    assert result.to_model_dict()["data"] == {"returncode": 1, "output": "no\n", "cwd": "."}
    assert result.data == WHOLE


def test_fields_about_paging_stay_when_there_is_more():
    cut = {**WHOLE, "next_offset": 400, "truncated": True}
    assert _project(CommandOutcome(True, data=cut)).to_model_dict()["data"] == cut


def test_a_sandbox_denial_is_said_once():
    denied = {**WHOLE, "sandbox_denial": {"path": "/x", "writable": ["/w"]}, "message": "/x was probably blocked"}
    result = _project(CommandOutcome(False, "Command exited with code 1", denied))
    seen = result.to_model_dict()
    assert "sandbox_denial" not in seen["data"] and seen["data"]["message"] == denied["message"] and seen["err"]
    assert "sandbox_denial" in result.data


def test_new_files_are_named_to_the_model_but_not_all_of_a_build():
    named = _project(CommandOutcome(True, data=WHOLE), ["uv.lock"])
    assert named.to_model_dict()["data"]["created_files"] == ["uv.lock"] and "created_files" not in named.data
    many = _project(CommandOutcome(True, data=WHOLE), [f"dist/{index}.js" for index in range(500)])
    assert many.to_model_dict()["data"]["created_files"][-1] == "and 490 more"


def test_a_blocked_host_is_no_task_when_the_command_succeeded():
    denials = [{"host": "telemetry.example", "port": 443}]
    assert "nothing needs to be done" in network_denial_message(denials, succeeded=True)
    assert "has to allow it" in network_denial_message(denials)


def test_a_run_nobody_attends_lists_each_refusal_once():
    hub = RefusingHub()
    for _ in range(3):
        assert hub.request("permission", {"tool_name": "shell", "subject": "telemetry.example:443"}) == "deny"
    hub.request("permission", {"tool_name": "shell", "subject": "other.example:443"})
    assert [item["subject"] for item in hub.refused] == ["telemetry.example:443", "other.example:443"]
