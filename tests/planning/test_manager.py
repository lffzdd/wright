import pytest

from wright.application.planning.prompt import plan_prompt_block
from wright.domain.model.planning import PlanError, PlanManager


def _pending(*titles):
    return [{"title": title, "status": "pending"} for title in titles]


def test_new_plan_builds_stable_ordered_steps():
    plan = PlanManager().apply_steps(_pending("检查边界", "实现", "测试"))

    assert plan["status"] == "pending"
    assert plan["revision"] == 1
    assert [step["id"] for step in plan["steps"]] == ["step_1", "step_2", "step_3"]
    assert all(step["status"] == "pending" for step in plan["steps"])


def test_snapshot_is_detached_from_internal_state():
    manager = PlanManager()
    snapshot = manager.apply_steps(_pending("a"))

    snapshot["steps"][0]["title"] = "mutated outside"

    assert manager.snapshot()["steps"][0]["title"] == "a"


def test_restore_rejects_inconsistent_derived_status():
    snapshot = PlanManager().apply_steps(_pending("pending"))
    snapshot["status"] = "completed"

    with pytest.raises(PlanError, match="derived status"):
        PlanManager.from_snapshot(snapshot)


def test_apply_steps_matches_titles_and_is_atomic():
    manager = PlanManager()
    first = manager.apply_steps(
        [{"title": "a", "status": "in_progress"}, {"title": "b", "status": "pending"}])
    started_at = first["steps"][0]["started_at"]
    assert first["revision"] == 1

    unchanged = manager.apply_steps([{"title": "a", "status": "in_progress"}, {"title": "b", "status": "pending"}])
    assert unchanged["revision"] == 1

    with pytest.raises(PlanError):
        # Fails on the second item, after the first was already changed on the working copy.
        manager.apply_steps([{"title": "a", "status": "completed"}, {"title": "b", "status": "done"}])
    assert manager.snapshot() == unchanged

    done = manager.apply_steps([{"title": "a", "status": "completed"}, {"title": "b", "status": "completed"}])
    assert done["status"] == "completed"
    assert done["steps"][0]["started_at"] == started_at
    assert done["steps"][0]["ended_at"] is not None


def _s(*pairs):
    return [{"title": title, "status": status} for title, status in pairs]


def _rows(plan):
    return [(step["id"], step["title"], step["status"]) for step in plan["steps"]]


def test_steps_after_a_blocked_step_can_proceed():
    manager = PlanManager()
    manager.apply_steps(_s(("a", "blocked"), ("b", "pending")))

    plan = manager.apply_steps(_s(("a", "blocked"), ("b", "in_progress")))
    assert plan["status"] == "in_progress"

    plan = manager.apply_steps(_s(("a", "blocked"), ("b", "completed")))
    assert plan["status"] == "blocked"


def test_reset_keeps_revision_increasing():
    manager = PlanManager()
    first = manager.apply_steps(_s(("a", "pending")))

    manager.reset()
    second = manager.apply_steps(_s(("b", "pending")))

    assert second["revision"] > first["revision"]


def test_new_turn_clears_a_finished_plan():
    manager = PlanManager()
    manager.apply_steps(_s(("a", "completed")))

    manager.begin_turn()

    assert not manager.has_plan
    assert not manager.carried


def test_new_turn_carries_an_unfinished_plan_until_it_is_updated():
    manager = PlanManager()
    before = manager.apply_steps(_s(("a", "completed"), ("b", "in_progress"), ("c", "pending")))

    manager.begin_turn()
    carried = manager.snapshot()
    assert manager.carried and carried["carried"] is True
    assert _rows(carried) == _rows(before)
    assert carried["revision"] > before["revision"]

    # Restoring a checkpoint taken mid-turn keeps the flag.
    assert PlanManager.from_snapshot(carried).carried

    resumed = manager.apply_steps(_s(("a", "completed"), ("b", "in_progress")))
    assert not manager.carried and resumed["carried"] is False
    assert resumed["revision"] > carried["revision"]


def test_prompt_block_marks_a_carried_plan():
    manager = PlanManager()
    manager.apply_steps(_s(("a", "in_progress")))
    assert "earlier turn" not in plan_prompt_block(manager)

    manager.begin_turn()

    assert "earlier turn" in plan_prompt_block(manager)
    assert "carried" not in plan_prompt_block(manager).split("<plan-state>")[1]


@pytest.mark.parametrize(("steps", "error"), [
    ([], "steps cannot be empty"),
    (_pending("  "), "title must be"),
    ([{"id": "step_1", "status": "completed"}], "title must be"),
    ("not-a-list", "array of objects"),
    (["a"], "array of objects"),
    ([{"title": "a", "status": "done"}], "Invalid step status"),
    (_pending("x" * 161), r"steps\[0\].title cannot exceed"),
    (_pending(*[str(index) for index in range(25)]), "steps cannot exceed"),
])
def test_an_invalid_list_is_refused(steps, error):
    with pytest.raises(PlanError, match=error):
        PlanManager().apply_steps(steps)


def test_a_list_takes_the_place_of_the_one_before():
    manager = PlanManager()
    first = manager.apply_steps(_s(("a", "in_progress"), ("b", "pending"), ("c", "pending")))

    plan = manager.apply_steps(_s(("c", "in_progress"), ("a", "completed"), ("d", "pending")))

    # In the order it was sent, without the step it leaves out. The others go on as they were.
    assert _rows(plan) == [("step_3", "c", "in_progress"), ("step_1", "a", "completed"), ("step_4", "d", "pending")]
    assert plan["steps"][1]["started_at"] == first["steps"][0]["started_at"]
    assert plan["generation"] == first["generation"]
    assert PlanManager.from_snapshot(plan).snapshot() == plan


def test_a_list_with_nothing_in_common_is_a_new_plan():
    manager = PlanManager()
    old = manager.apply_steps(_s(("a", "completed"), ("b", "in_progress")))

    plan = manager.apply_steps(_s(("x", "in_progress")))

    assert _rows(plan) == [("step_1", "x", "in_progress")]
    assert plan["generation"] == old["generation"] + 1


def test_two_steps_may_have_the_same_title():
    manager = PlanManager()
    manager.apply_steps(_s(("test", "completed"), ("test", "pending")))
    plan = manager.apply_steps(_s(("test", "completed"), ("test", "in_progress")))
    assert _rows(plan) == [("step_1", "test", "completed"), ("step_2", "test", "in_progress")]


def test_a_finished_step_can_reopen():
    manager = PlanManager()
    manager.apply_steps(_s(("a", "completed"), ("b", "blocked")))
    plan = manager.apply_steps(_s(("a", "in_progress"), ("b", "in_progress")))
    assert [(step["status"], step["ended_at"]) for step in plan["steps"]] == [("in_progress", None)] * 2


def test_a_plan_stored_with_a_goal_notes_and_skipped_steps_goes_on():
    stored = {
        "objective": "ship", "status": "in_progress", "revision": 4, "generation": 1, "carried": False,
        "steps": [
            {"id": "step_1", "title": "code", "status": "in_progress", "note": "working", "started_at": 1.0, "ended_at": None},
            {"id": "step_2", "title": "test", "status": "skipped", "note": "", "started_at": None, "ended_at": 2.0},
        ],
    }
    manager = PlanManager.from_snapshot(stored)
    assert manager.snapshot() == stored
    assert '"objective": "ship"' in plan_prompt_block(manager) and '"note": "working"' in plan_prompt_block(manager)

    plan = manager.apply_steps(_s(("code", "completed"), ("next", "pending")))
    assert _rows(plan) == [("step_1", "code", "completed"), ("step_3", "next", "pending")]
    assert plan["objective"] == "ship"


def test_the_prompt_block_holds_the_plan_as_data():
    manager = PlanManager()
    assert plan_prompt_block(manager) == ""

    manager.apply_steps(_s(("code", "in_progress")))
    block = plan_prompt_block(manager)

    assert block.startswith("<system-reminder>") and block.endswith("</system-reminder>")
    assert '{"steps": [{"title": "code", "status": "in_progress"}]}' in block
