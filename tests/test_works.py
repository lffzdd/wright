"""Works: agents put together from blocks, with a name and instructions of their own."""

from __future__ import annotations

from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.test_blocks import BASIC, _names, _prompt, opened, project  # noqa: F401
from wright.application.composition.knowledge import KnowledgeLibrary
from wright.application.composition.works import WorkSettings
from wright.application.session.controls import (
    ControlAction,
    apply_control,
    interpret_control,
)
from wright.application.session.directory import SessionDirectory, SessionDirectoryError
from wright.application.session.service import SessionService, SessionServiceError
from wright.core.paths import builtin_works_dir
from wright.domain.model.settings import KnowledgeSettings
from wright.domain.model.work import Work, WorkError
from wright.domain.prompt import LASTING_RULES, RULES_ALONE, RULES_AND_MEMORY
from wright.infrastructure.persistence.session.codec import (
    _deserialize_session,
    _serialize_session,
)
from wright.infrastructure.storage.works import FileWorks
from wright.interfaces.commands import control_text
from wright.interfaces.session_operations import session_operations
from wright.interfaces.tui.app import WrightTUI
from wright.interfaces.tui.composer import MultilineComposer
from wright.interfaces.tui.renderer import TUIRenderer

pytestmark = pytest.mark.usefixtures("project")


def test_the_ready_made_ones_are_the_same_in_both_languages():
    english, chinese = (WorkSettings(language).describe()["works"] for language in ("en", "zh-CN"))
    assert [work["id"] for work in english] == ["coding", "ask", "review", "writing"]
    for one, other in zip(english, chinese, strict=True):
        assert one["blocks"] == other["blocks"] and one["icon"] == other["icon"] and one["color"] == other["color"]
        assert one["instructions"] and other["instructions"] and len(one["starters"]) == len(other["starters"]) == 4
    assert builtin_works_dir("fr") == builtin_works_dir("en")


def test_a_work_is_made_changed_and_removed():
    works = WorkSettings("en")
    made = works.save(None, {"name": "写周报", "instructions": "Short: it is read on a phone.", "blocks": ["git"]})
    assert made["id"].startswith("work-") and made["blocks"] == ["git"] and not made["builtin"]
    assert works.save(None, {"name": "Weekly Report"})["id"] == "weekly-report"
    assert works.save(None, {"name": "Weekly report"})["id"] == "weekly-report-2"
    changed = works.save(made["id"], {"description": "a: b\n--- c", "starters": [{"title": "Go", "prompt": "One\n\ntwo"}]})
    assert changed["description"] == "a: b --- c" and changed["instructions"] == made["instructions"]
    assert changed["starters"] == [{"title": "Go", "prompt": "One\n\ntwo"}]
    assert made["id"] not in {work["id"] for work in works.delete(made["id"])["works"]}
    with pytest.raises(WorkError):
        works.save(made["id"], {"name": "gone"})
    for wrong in ({"name": " "}, {"name": "x", "blocks": ["permissions"]}):
        with pytest.raises(WorkError):
            works.save(None, wrong)


def test_a_ready_made_one_can_be_changed_and_come_back():
    works = WorkSettings("en")
    assert works.save("review", {"instructions": "Only security."})["changed"]
    works.delete("review")
    again = next(work for work in works.describe()["works"] if work["id"] == "review")
    assert again["builtin"] and not again["changed"] and "Only security" not in again["instructions"]
    # Changed back by hand is the same as never changed.
    works.save("review", {"instructions": "Only security."})
    assert not works.save("review", {"instructions": again["instructions"]})["changed"]


def test_a_conversation_runs_as_a_work_and_follows_its_changes(opened):  # noqa: F811
    works = WorkSettings("en")
    made = works.save(None, {"name": "Bare", "instructions": "Answer in one word.", "blocks": []})
    runtime = opened()
    service = SessionService(runtime)
    assert "What you are for" not in _prompt(runtime)

    allowed = runtime.session_state.authorization.permission_mode
    assert service.set_work(made["id"])["work"] == made["id"]
    assert _names(runtime) == set() and "Answer in one word." in _prompt(runtime) and '"Bare"' in _prompt(runtime)
    assert runtime.session_state.authorization.permission_mode == allowed

    works.save(made["id"], {"instructions": "Answer in two words.", "blocks": ["plan"]})
    runtime.agent.refresh_tools()
    assert "two words" in _prompt(runtime) and "update_plan" in _names(runtime)
    # Its own choice of blocks goes before that of the work.
    service.set_blocks(["minimal"])
    assert _names(runtime) == BASIC and "two words" in _prompt(runtime)
    service.set_blocks(None)

    # Deleted: the conversation goes on as it was, also after it is opened again.
    works.delete(made["id"])
    runtime.agent.refresh_tools()
    assert "two words" in _prompt(runtime)
    assert _deserialize_session(_serialize_session(runtime.session_state)).work["name"] == "Bare"
    with pytest.raises(SessionServiceError):
        service.set_work(made["id"])

    service.set_work("")
    assert "two words" not in _prompt(runtime) and "spawn_agent" in _names(runtime)


def test_a_work_fitted_into_another_is_a_subagent_with_its_own_blocks(opened):  # noqa: F811
    works = WorkSettings("en")
    reader = works.save(None, {"name": "查资料", "description": "Looks things up", "instructions": "Cite.", "blocks": ["web"]})
    lead = works.save(None, {"name": "Lead", "blocks": [], "works": [reader["id"], "gone"]})
    # It cannot start others without the block for it, so that comes along, and takes them with it when it goes.
    assert lead["blocks"] == ["agents"]
    runtime = opened()
    service = SessionService(runtime)
    assert "查资料" not in _spawn(runtime).description

    service.set_work(lead["id"])
    assert "- 查资料: Looks things up" in _spawn(runtime).description and "web_fetch" not in _names(runtime)
    told = runtime.session_tools.prepared.profile.work_instructions
    assert "- 查资料: Looks things up" in told and "spawn_agent" in told
    definition = runtime.session_tools._agents.get("查资料")
    names = {tool.name for tool in definition.offered}
    assert "web_fetch" in names and "spawn_agent" not in names and "glob" not in names
    assert definition.instructions == "Cite." and definition.project_instructions is False

    # Renamed at the workbench: known by the new name from the next message on.
    works.save(reader["id"], {"name": "Reader"})
    runtime.agent.refresh_tools()
    assert "- Reader: " in _spawn(runtime).description and "查资料" not in _spawn(runtime).description

    assert works.save(lead["id"], {"blocks": ["plan"]})["works"] == []
    service.set_work("")
    assert "Reader" not in _spawn(runtime).description


def _spawn(runtime):
    return next(tool for tool in runtime.session_tools.prepared.tools if tool.name == "spawn_agent")


def test_a_shared_work_brings_the_works_fitted_into_it_and_takes_no_place(opened):  # noqa: F811
    works = WorkSettings("en")
    reader = works.save(None, {"name": "Reader", "instructions": "Cite.", "blocks": ["web"], "model": "slow"})
    lead = works.save(None, {
        "name": "Lead", "instructions": "Ask others.\n---\nEnd.", "blocks": ["agents"], "works": [reader["id"], "review"],
    })
    file = works.share(lead["id"])
    assert file["file_name"] == "Lead.md" and "slow" not in file["text"]
    seen = works.read_shared(file["text"])
    assert seen["work"]["instructions"] == lead["instructions"] and seen["missing"] == []
    assert [item["name"] for item in seen["includes"]] == ["Reader"]

    works.delete(reader["id"])
    works.save(None, {"name": "Reader", "instructions": "Another one."})
    taken = works.take_shared(file["text"])
    by_id = {item["id"]: item for item in taken["works"]}
    made = by_id[taken["id"]]
    assert made["id"] != lead["id"] and by_id[lead["id"]] == lead
    brought, builtin = made["works"]
    assert builtin == "review" and by_id[brought]["instructions"] == "Cite."
    # Taken in once more, the one fitted into it is there already.
    again = works.take_shared(file["text"])
    assert {item["id"]: item for item in again["works"]}[again["id"]]["works"][0] == brought


def test_a_file_that_is_no_work_is_refused_and_unknown_ones_are_named(opened):  # noqa: F811
    works = WorkSettings("en")
    before = works.describe()
    with pytest.raises(WorkError):
        works.take_shared("---\nblocks: 3\n---\n")
    seen = works.read_shared("---\nname: X\nblocks: [agents]\nworks: [nowhere, review]\n---\n")
    assert seen["missing"] == ["nowhere"] and seen["work"]["works"] == ["review"]
    assert works.describe() == before


def test_a_work_looks_only_in_the_documents_chosen_for_it(opened, project):  # noqa: F811
    root, _ = project
    for name in ("specs", "notes"):
        (root / name).mkdir(exist_ok=True)
        (root / name / "a.md").write_text(f"The release train leaves on Monday, say the {name}.\n", encoding="utf-8")
    library = KnowledgeLibrary(KnowledgeSettings(), root)
    library.add_path("specs", False)
    library.add_path("notes", True)
    works = WorkSettings("en")
    everything = works.save(None, {"name": "All", "blocks": ["knowledge"]})
    specs = works.save(None, {"name": "Specs", "blocks": ["knowledge"], "knowledge": [f"project:path:{root / 'specs'}"]})
    gone = works.save(None, {"name": "Gone", "blocks": ["knowledge"], "knowledge": ["everywhere:file:old.pdf"]})
    lead = works.save(None, {"name": "Lead", "blocks": [], "works": [specs["id"]]})
    # The setting is off: the blocks of the work decide.
    runtime = opened()
    service = SessionService(runtime)
    assert "knowledge_search" not in _names(runtime)

    def found(tools):
        tool = next(tool for tool in tools if tool.name == "knowledge_search")
        data = tool.call({"query": "release train"}, None).data
        return {hit["source"].split("/")[-2] for hit in data["hits"]}, data.get("note", "")

    for work, expected in ((everything, {"specs", "notes"}), (specs, {"specs"}), (gone, set())):
        service.set_work(work["id"])
        hits, note = found(runtime.session_tools.prepared.tools)
        assert hits == expected and bool(note) == (not expected)
        assert found(runtime.session_tools._offered[0])[0] == expected
    service.set_work(lead["id"])
    assert found(runtime.session_tools._agents.get("Specs").offered)[0] == {"specs"}

    # The choice is of this computer's documents, so it stays behind.
    assert "knowledge:" not in works.share(specs["id"])["text"]


def test_the_terminal_chooses_a_work_by_its_name(opened):  # noqa: F811
    WorkSettings("en").save(None, {"name": "写周报", "description": "Sums up the week", "blocks": ["plan"]})
    service = SessionService(opened())
    shown = control_text(ControlAction("work"), apply_control(service, ControlAction("work")), {})
    assert "● Wright" in shown and "○ 写周报  Sums up the week" in shown

    action = interpret_control("/work 写周报")
    assert "写周报" in control_text(action, apply_control(service, action), {})
    assert service.runtime.session_state.work["name"] == "写周报"
    assert apply_control(service, ControlAction("work", "REVIEW"))["current"] == "review"
    with pytest.raises(ValueError, match="unknown work"):
        apply_control(service, ControlAction("work", "nobody"))
    assert apply_control(service, ControlAction("work", "default"))["current"] == ""


def test_the_command_line_starts_a_new_conversation_as_a_work(project):  # noqa: F811
    root, _ = project

    def opening(work):
        return SessionDirectory(root, base_args=Namespace(work=work, model=None), interface="test", operations=session_operations)

    directory = opening("Review")
    try:
        assert directory.open().service.works()["current"] == "review"
    finally:
        directory.shutdown()
    directory = opening("nobody")
    try:
        with pytest.raises(SessionDirectoryError, match="unknown work"):
            directory.open()
        assert not directory._sessions and len(directory.checkpoints.list_recent_sessions()) == 1
    finally:
        directory.shutdown()


@pytest.mark.anyio
async def test_the_full_screen_terminal_offers_the_works_to_choose_from(opened):  # noqa: F811
    service = SessionService(opened())
    app = WrightTUI(service.runtime, renderer=TUIRenderer(), service=service)
    async with app.run_test(size=(100, 40)) as pilot:
        composer = app.query_one("#composer", MultilineComposer)
        composer.set_text("/work")
        composer.post_message(MultilineComposer.Submitted("/work"))
        await pilot.pause(0.3)
        names = [str(button.label) for button in app.screen.query(".dialog-choices ChoiceButton")]
        assert names[0] == "1. Wright ✓" and names[3] == "4. Review"
        await pilot.press("4")
        await pilot.pause(0.3)
        assert service.works()["current"] == "review"


def test_a_work_can_propose_a_change_to_its_instructions_and_no_more(opened):  # noqa: F811
    works = WorkSettings("en")
    made = works.save(None, {"name": "Letters", "instructions": "You answer letters.\n- Under 120 words.", "blocks": []})
    runtime = opened()
    # Wright itself has no instructions of its own, so it costs nothing there.
    offered = lambda: {schema["name"] for schema in runtime.agent.tool_schemas}  # noqa: E731
    assert "suggest_instructions" not in offered()
    service = SessionService(runtime)
    service.set_work(made["id"])
    assert "suggest_instructions" in offered()
    # Subagents and scheduled runs have nobody to say it to.
    assert "suggest_instructions" not in {tool.name for tool in runtime.assembled_base_tools}
    tool = next(tool for tool in runtime.session_tools.prepared.tools if tool.name == "suggest_instructions")
    result = tool.call({"old": "Under 120 words.", "new": "Under 60 words."}, None)
    assert result.ok and result.data["work"] == made["id"] and "Under 60" in result.data["new"]
    # Lines copied along with the one that changes are left out.
    whole = tool.call({"old": made["instructions"], "new": made["instructions"].replace("120", "60")}, None)
    assert (whole.data["old"], whole.data["new"]) == ("- Under 120 words.", "- Under 60 words.")
    longer = tool.call({"old": "- Under 120 words.", "new": "- Under 120 words.\n- Sign."}, None)
    assert longer.data["new"] == "- Under 120 words.\n- Sign."
    assert not tool.call({"old": "Under 100 words.", "new": "x"}, None).ok and not tool.call({"new": " "}, None).ok
    assert runtime.session_tools.works.get(made["id"]).instructions == made["instructions"]


def test_rules_for_the_work_are_kept_apart_from_memory(opened):  # noqa: F811
    works = WorkSettings("en")
    runtime = opened()
    service = SessionService(runtime)
    assert LASTING_RULES not in _prompt(runtime)
    service.set_work(works.save(None, {"name": "Plain", "blocks": []})["id"])
    assert LASTING_RULES + RULES_ALONE in _prompt(runtime) and RULES_AND_MEMORY not in _prompt(runtime)
    service.set_work(works.save(None, {"name": "Remembers", "blocks": ["memory"]})["id"])
    assert RULES_AND_MEMORY + LASTING_RULES in _prompt(runtime) and RULES_ALONE not in _prompt(runtime)


def test_saves_at_the_same_time_leave_a_whole_file(tmp_path):
    works = FileWorks(tmp_path / "works", builtin_works_dir("en"))
    drafts = [Work(id="mine", name="Mine", instructions=word * size) for word, size in (("说明", 9000), ("a", 40), ("长", 3000), ("b", 700))]
    with ThreadPoolExecutor(8) as pool:
        for done in [pool.submit(works.save, draft) for draft in drafts * 25]:
            done.result()
    assert works.get("mine").instructions in {draft.instructions for draft in drafts}
    assert [path.name for path in (tmp_path / "works").iterdir()] == ["mine.md"]
