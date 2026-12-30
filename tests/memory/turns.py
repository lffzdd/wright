"""Whole turns for memory tests."""

from unittest.mock import Mock

from tests.memory.test_tools_and_manager import _session
from wright.application.agent.model_turn import ModelTurnRunner


def _turn(session, text):
    session.active_turn_start_message_index = len(session.message_records)
    session.agent_root_turn_id = f"turn-{len(session.message_records)}"
    session.message_records.extend(_session(text).message_records)
    session.current_goal = lambda: text


def _runner(manager, session):
    return ModelTurnRunner(
        Mock(context_limit=None),
        session,
        Mock(),
        memory=manager,
        context_builder=Mock(),
        prompt_manager=Mock(plan_reminder=Mock(return_value=("", False)), reads_results=Mock(return_value=False)),
        tool_schemas=[],
        tool_names={},
        emit_lifecycle=Mock(),
        is_cancelled=Mock(),
        record_auxiliary_usage=Mock(),
        render_system_prompt=lambda: "BASE " + manager.instructions(),
    )
