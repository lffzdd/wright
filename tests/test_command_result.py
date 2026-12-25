"""What the model reads of a command's result. Interfaces keep all fields."""

from wright.domain.model.command import CommandOutcome
from wright.infrastructure.tools.command.command import _project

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
