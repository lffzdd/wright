"""What a closed session did not get to read is read by the next one, once."""

from datetime import timedelta
from unittest.mock import Mock

import pytest

from tests.memory.test_extraction import _finished_turn
from tests.memory.test_extraction_batches import finish, reply
from tests.memory.test_tools_and_manager import _setup
from wright.application.composition.memory_assembly import assemble_memory_manager
from wright.application.memory.dto import WriteRequest
from wright.application.memory.left_over import HOLD_SECONDS, MAX_TRIES, READING_SECONDS
from wright.application.memory.llm_util import SideQueryResult
from wright.domain.model.memory import GLOBAL_SPACE_ID

SAID = "以后回答都用三句话以内。"
FAILED = SideQueryResult("", True, "APIConnectionError", None, 1, "mock")


def _answer(ref="ev-u-same"):
    return Mock(return_value=reply({
        "action": "create", "scope": "user_global", "stated": True, "kind": "rule", "subject": "user",
        "content": SAID, "source_refs": [ref],
    }))


def _later(manager, seconds):
    clock = manager.service.clock
    manager.service.clock = lambda: clock() + timedelta(seconds=seconds)


@pytest.fixture
def left(tmp_path):
    """A session that was killed after the user mentioned something, and the next one in the project."""
    first, _ = _setup(tmp_path)
    first.session_repository = object()
    old = _finished_turn(tmp_path)
    old.session_id = "old"
    finish(first, old, 1, SAID)
    second = assemble_memory_manager(None, directory=tmp_path / "memory")
    second.bind_project(tmp_path / "proj")
    second._side_query = _answer()
    new = _finished_turn(tmp_path)
    new.session_id = "new"
    new.pending_episode_finalizes = []
    return first, old, second, new


def _facts(manager):
    return [fact.content for fact in manager.service.list_facts()]


def test_the_next_session_reads_what_a_killed_one_left(left):
    first, old, second, new = left
    _later(second, HOLD_SECONDS + 1)
    second.recover_pending(new)
    assert second.extraction_delay() is not None
    second.flush_extraction(new)
    assert _facts(second) == [SAID]
    assert "r1" not in getattr(new, "semantic_extract_receipts", {})
    # Opened again, the first one does not read it a second time.
    first._side_query = _answer()
    first.flush_extraction(old)
    first._side_query.assert_not_called()
    assert old.semantic_extract_receipts["r1"]["reason_codes"] == ["taken_over"]


def test_a_session_that_is_still_there_keeps_its_turns(left):
    first, old, second, new = left
    second.recover_pending(new)
    second.flush_extraction(new)
    second._side_query.assert_not_called()
    first._side_query = _answer()
    first.flush_extraction(old)
    assert _facts(first) == [SAID]
    _later(second, HOLD_SECONDS + 1)
    second.recover_pending(new)
    assert second.extraction_delay() is None


def test_a_reading_cut_off_at_closing_is_soon_free(left):
    first, old, second, new = left
    first._side_query = Mock(side_effect=SystemExit)
    with pytest.raises(SystemExit):
        first.flush_extraction(old, closing=True)
    second.recover_pending(new)
    assert second.extraction_delay() is None
    _later(second, READING_SECONDS + 1)
    second.recover_pending(new)
    second.flush_extraction(new)
    assert _facts(second) == [SAID]


def test_a_closing_session_passes_on_what_it_took_over(left):
    _, _, second, new = left
    _later(second, HOLD_SECONDS + 1)
    second.recover_pending(new)
    second.flush_extraction(new, closing=True)
    second._side_query.assert_not_called()
    new.session_id = "third"
    second.recover_pending(new)
    second.flush_extraction(new)
    assert _facts(second) == [SAID]


def test_an_unreachable_model_is_asked_again_a_few_times(left):
    _, _, second, new = left
    second._side_query = Mock(return_value=FAILED)
    for number in range(MAX_TRIES + 3):
        _later(second, HOLD_SECONDS + 1)
        new.session_id = f"s{number}"
        second.recover_pending(new)
        second.flush_extraction(new)
    # Taking it over and reading it each count.
    assert 1 <= second._side_query.call_count <= MAX_TRIES
    assert _facts(second) == []


def test_a_conversation_that_is_not_kept_leaves_nothing(tmp_path):
    manager, _ = _setup(tmp_path)
    finish(manager, _finished_turn(tmp_path), 1, SAID)
    assert manager.extraction_delay() is not None
    assert manager.service.store.list_queued_turns([manager.repo_space_id], free_at=float("inf"), limit=5) == []


def test_what_was_forgotten_or_rewound_is_not_read_later(left):
    first, old, second, new = left
    kept = second.service.write_fact(WriteRequest(
        content="回答要短", kind="rule", space_id=GLOBAL_SPACE_ID, subject="user", actor="user",
    )).fact
    second.service.forget(kept.id, actor="user")
    _later(second, HOLD_SECONDS + 1)
    second.recover_pending(new)
    assert second.extraction_delay() is None

    finish(first, old, 2, SAID)
    first.discard_turns(old, ["r2"])
    second.recover_pending(new)
    assert second.extraction_delay() is None
