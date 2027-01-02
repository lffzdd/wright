"""The blocks an agent is put together from."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.responses import event, response
from wright.application.composition.blocks import BlockSettings
from wright.application.composition.runtime import assemble_runtime, shutdown_runtime
from wright.application.composition.runtime_config import RuntimeConfig
from wright.application.composition.settings import settings_service
from wright.application.session.controls import ControlAction, apply_control
from wright.application.session.service import SessionService
from wright.domain.model.blocks import (
    BASICS,
    BLOCK_IDS,
    BLOCKS,
    IMPLIED,
    PRESETS,
    BlockPlace,
    block_of,
    compact,
    expand,
    from_named,
    from_stored,
    named,
    preset_of,
    saved_sets,
    stored,
)
from wright.domain.model.session.block_marks import block_mark
from wright.domain.model.session.quotes import for_model
from wright.domain.model.tool_names import BUILTIN_TOOL_NAMES
from wright.infrastructure.persistence.session.codec import (
    _deserialize_session,
    _serialize_session,
)
from wright.interfaces.commands import control_text, fixed_tokens
from wright.interfaces.rendering.tool import outcome
from wright.utils.token_counter import estimate_tokens

# Commands do the searching, but not on Windows.
BASIC = {"read", "write", "edit", "shell", "shell_output", "shell_kill", *({"grep", "glob"} if sys.platform == "win32" else ())}
# What a set has that does not say otherwise.
FILES = ("instructions", *IMPLIED)
ALWAYS = {"read_result", "tool_search", "call_tool", "submit_result", "suggest_blocks", "suggest_instructions", "suggest_preset"}


def test_every_tool_is_in_one_block_or_always_there():
    assert {name for name in BUILTIN_TOOL_NAMES if not block_of(name)} == ALWAYS
    listed = [tool for block in BLOCKS for tool in block.tools]
    assert len(listed) == len(set(listed)) and set(listed) <= BUILTIN_TOOL_NAMES
    assert block_of("mcp__docs__search") == "mcp"


def test_a_set_is_stored_by_its_preset_and_keeps_an_order_of_its_own():
    assert expand(["bare"]) == ("instructions",) and expand(["minimal"]) == FILES and expand(["all"]) == BLOCK_IDS
    assert expand(["web", "coding", "from-a-later-version"])[0] == "web"
    assert compact(BLOCK_IDS) == ("all",)
    assert compact(["instructions"]) == ("bare",) and compact(FILES) == ("minimal",)
    turned = tuple(reversed(PRESETS["coding"]))
    assert compact(turned) == (*turned, "coding") and expand(compact(turned)) == turned
    assert compact((*FILES, "memory", "web")) == (*FILES, "memory", "web")
    # What cannot be on now does not make a set another one.
    assert preset_of([name for name in BLOCK_IDS if name != "images"], unusable={"images"}) == "all"
    assert saved_sets(["Look things up: bare web browser", "Bare: bare"]) == {
        "Look things up": ("instructions", "web", "browser"), "Bare": ("instructions",),
    }


def test_a_set_from_before_they_were_blocks_keeps_files_commands_and_instructions():
    assert from_stored(["web", "memory"]) == (*FILES, "web", "memory") and from_stored([]) == FILES
    assert saved_sets(["Look things up: web browser"]) == {"Look things up": (*FILES, "web", "browser")}
    for chosen in ((), ("web",), ("web", "instructions", "read"), (*BASICS, "web"), (*IMPLIED, "web"), PRESETS["coding"]):
        assert from_stored(stored(chosen)) == chosen == from_stored(compact(chosen))


def test_a_set_that_names_a_block_there_is_no_more_goes_on_without_it(project):
    assert from_stored(["bare", "read", "edit", "habits"]) == ("instructions", "read", "edit")
    assert from_stored(["bare", "read", "no-habits"]) == ("instructions", "read")
    root, settings = project
    settings(tools={"blocks": ["bare", "read", "habits"]})
    assert BlockSettings(root).describe()["on"] == ["instructions", "read"]
    # A page that was opened before may still send it.
    assert BlockSettings(root).choose("user", ["read", "habits", "web"])["on"] == ["read", "web"]


def test_the_instructions_are_on_until_they_are_taken_off(project, opened):
    # Sets from before they were a block do not name them. Taken off, that is written down.
    assert from_named(["web"]) == ("instructions", "web") and named(["web"]) == ("web", "no-instructions")
    for chosen in ((), ("web",), ("web", "instructions")):
        assert from_named(named(chosen)) == chosen
    root, _ = project
    board = BlockSettings(root)
    text = board.prompt("instructions")["text"]
    assert "Before you change code" in text and text in _prompt(opened())
    without = [name for name in board.describe()["on"] if name != "instructions"]
    assert board.choose("user", without)["on"] == without
    runtime = opened()
    assert "Before you change code" not in _prompt(runtime) and "What you are for" not in _prompt(runtime)
    service = SessionService(runtime)
    # One conversation can have them all the same, and keeps to that.
    assert "instructions" in apply_control(service, ControlAction("blocks", "+instructions"))["on"]
    assert text in _prompt(runtime)
    service.set_blocks(["web"])
    assert _deserialize_session(_serialize_session(runtime.session_state)).blocks == ["web"]


@pytest.fixture
def project(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("WRIGHT_HOME", str(home))
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder")
    monkeypatch.setenv("TAVILY_API_KEY", "")  # a developer's own .env would add the search tool partway
    for name in ("WRIGHT_BLOCKS", "WRIGHT_MEMORY_ENABLED", "WRIGHT_KNOWLEDGE_ENABLED", "WRIGHT_IMAGE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    home.mkdir()
    root = tmp_path / "project"
    root.mkdir()

    def settings(**sections):
        (home / "settings.json").write_text(json.dumps({"llm": {"model": "openai/gpt-6-luna"}, **sections}))

    settings()
    return root, settings


@pytest.fixture
def opened(project):
    root, _ = project
    runtimes = []

    def start(**options):
        runtime = assemble_runtime(RuntimeConfig(workspace=root, **options), start_automation=False)
        runtimes.append(runtime)
        return runtime

    yield start
    for runtime in runtimes:
        shutdown_runtime(runtime)


def _names(runtime):
    """Without the tools that only show the user something: a missing block, a change to the instructions, a new preset."""
    return {schema["name"] for schema in runtime.agent.tool_schemas} - {"suggest_blocks", "suggest_instructions", "suggest_preset"}


def _suggested(runtime):
    """The blocks the agent may say it lacks."""
    tool = next((schema for schema in runtime.agent.tool_schemas if schema["name"] == "suggest_blocks"), None)
    return set(tool["parameters"]["properties"]["blocks"]["items"]["enum"]) if tool else set()


def _fixed(service):
    return sum(item["tokens"] for item in service.context_breakdown()["categories"] if item["group"] == "fixed")


def settings_of(root):
    return tuple(settings_service(root).load().tools.blocks)


def _prompt(runtime):
    return runtime.agent.render_prompt(runtime.session_tools.prepared)


def test_the_smallest_agent_has_few_tools_and_says_nothing_of_the_others(project, opened):
    _, settings = project
    settings(tools={"blocks": ["minimal"]})
    runtime = opened()

    assert _names(runtime) == BASIC
    assert runtime.agent.memory is None
    assert runtime.services.egress_guard is not None  # not a block
    said = _prompt(runtime) + json.dumps(runtime.agent.tool_schemas)
    for word in ("memory_write", "tool_search", "Long-term memory", "load_skill"):
        assert word not in said
    # Commands bring those in the background along.
    assert runtime.agent.tool_dispatcher.runtime.allow_background_tasks
    # Subagents and scheduled runs start from the same tools, but leave nothing running.
    others = (BASIC | {"grep", "glob"}) - {"shell_output", "shell_kill"}
    assert {tool.name for tool in runtime.assembled_base_tools} == others
    assert {tool.name for tool in runtime.application_host.base_tools} == others


@pytest.mark.skipif(sys.platform == "win32", reason="commands do not search there")
def test_the_search_tools_come_back_when_commands_leave_the_sandbox(project, opened):
    runtime = opened()
    assert not {"grep", "glob"} & _names(runtime)
    runtime.session_state.execution_mode = "host"
    # Not within a turn: other tools cost the prompt cache.
    assert runtime.session_tools.changed() is None
    assert {"grep", "glob"} <= {tool.name for tool in runtime.session_tools.changed(new_turn=True).tools}
    assert runtime.session_tools.changed(new_turn=True) is None


def test_an_agent_without_files_and_commands_says_nothing_of_them(project, opened):
    _, settings = project
    settings(tools={"blocks": ["bare"]})
    runtime = opened()
    said = _prompt(runtime)
    assert _names(runtime) == set() and "You cannot open files here" in said
    for word in ("coding", "path:line", "npm", "Commit", "Installed", "Git branch", "checkout"):
        assert word not in said, word

    service = SessionService(runtime)
    # What works only together with another block is not there alone.
    service.set_blocks(["read", "background"])  # the last was a block once
    assert {"read", "grep", "glob"} <= _names(runtime)
    assert not {"notebook_edit", "edit", "shell", "shell_output"} & _names(runtime)
    assert "path:line" in _prompt(runtime) and "You cannot open files" not in _prompt(runtime)
    # Typed by hand a set has them, as in the settings file.
    assert apply_control(service, ControlAction("blocks", "plan"))["on"] == [*FILES, "plan"]
    assert apply_control(service, ControlAction("blocks", "bare plan"))["on"] == ["instructions", "plan"]
    assert _deserialize_session(_serialize_session(runtime.session_state)).blocks == ["instructions", "plan"]


@pytest.mark.skipif(sys.platform == "win32", reason="commands do not search there")
def test_the_page_knows_the_tools_that_search_where_no_commands_can(project, opened):
    _, settings = project
    view = BlockSettings(project[0]).describe()
    # With everything on they are not there, and how they count is up to the page, where commands are switched.
    assert {tool["name"] for tool in view["search"]} == {"grep", "glob"}
    assert all(tool["tokens"] > 0 for tool in view["search"]) and [tool["name"] for tool in _row(view, "read")["tools"]] == ["read"]
    settings(tools={"blocks": ["bare", "read"]})
    runtime = opened()
    shown = runtime.session_tools.describe()
    assert {"read", *(tool["name"] for tool in shown["search"])} == _names(runtime) - {"suggest_blocks"}
    commands = {**shown, "on": ["instructions", "read", "shell"]}
    alone = {**shown, "on": ["instructions", "read"]}
    searching = sum(tool["tokens"] for tool in shown["search"])
    assert fixed_tokens(alone) == fixed_tokens({**alone, "search": []}) + searching
    assert fixed_tokens(commands) == fixed_tokens({**commands, "search": []})


@pytest.mark.skipif(sys.platform == "win32", reason="commands do not search there")
def test_a_tool_that_searches_is_switched_off_and_still_listed(project):
    board = BlockSettings(project[0])
    view = board.switch_tools(["grep"], False)
    assert {tool["name"]: tool.get("off") for tool in view["search"]} == {"grep": "grep", "glob": None}
    # Without commands anywhere they are among the tools for reading, each listed once.
    view = board.switch_tools(["shell"], False)
    assert [tool["name"] for tool in view["search"]] == ["grep"]
    assert sorted(tool["name"] for tool in _row(view, "read")["tools"]) == ["glob", "read"]


def test_an_agent_can_say_which_block_it_lacks(project, opened):
    _, settings = project
    runtime = opened()
    # With everything on there is nothing to say, and it costs nothing. What is not set up is not named either.
    assert _suggested(runtime) == set()
    service = SessionService(runtime)
    service.set_blocks(["read", "agents"])
    assert {"edit", "shell", "web", "memory"} <= _suggested(runtime)
    assert not {"read", "plan", "agents", "images", "mcp", "knowledge"} & _suggested(runtime)
    # Subagents have nobody to say it to, nor has a run that nobody watches.
    assert "suggest_blocks" not in {tool.name for tool in runtime.assembled_base_tools}
    settings(tools={"blocks": ["bare"]})
    alone = assemble_runtime(RuntimeConfig(workspace=project[0]), start_automation=False, single_run=True)
    try:
        assert _suggested(alone) == set()
    finally:
        shutdown_runtime(alone)

    calls = iter([
        response(calls=[{"name": "suggest_blocks", "arguments": {"blocks": ["edit"]}}]), response(content="I cannot change files."),
    ])

    class Model:
        context_limit = 128_000

        def __call__(self, messages, *, tools):
            yield event(next(calls))

    runtime.agent.llm = runtime.agent._model_turn.llm = Model()
    assert runtime.agent.run("change it") == "I cannot change files."
    # It only says so: the block is not on until the user puts it on.
    assert "edit" not in _names(runtime)
    assert "/blocks +edit" in outcome("suggest_blocks", {"suggested": ["edit"]}).summary


def test_a_block_that_is_not_set_up_costs_nothing(project, opened):
    root, settings = project
    settings(tools={"blocks": ["images", "mcp"]})
    assert _names(opened()) == BASIC
    # The board cannot show it, so a choice there leaves it; a preset is meant as it is.
    board = BlockSettings(root)
    assert board.choose("project", BASICS)["on"] == list(BASICS)
    assert set(settings_of(root)) >= {"images", "mcp"}
    board.choose("project", ["minimal"])
    assert settings_of(root) == ("minimal",)


def test_everything_is_on_without_a_choice(opened):
    runtime = opened()
    assert {"memory_write", "spawn_agent", "tool_search", "update_plan", "load_skill"} <= _names(runtime)
    assert runtime.agent.memory is not None and "Long-term memory" in _prompt(runtime)
    assert "shell_output" in _prompt(runtime)
    assert runtime.agent.tool_dispatcher.runtime.allow_background_tasks


def test_the_costs_add_up_to_what_a_request_holds(project, opened):
    _, settings = project
    for preset in PRESETS:
        settings(tools={"blocks": [preset]})
        runtime = opened()
        view = runtime.session_tools.describe()
        sent = sum(item["tokens"] for item in runtime.agent.preview_context()["categories"] if item["group"] == "fixed")
        assert view["preset"] == preset
        assert fixed_tokens(view) == pytest.approx(sent, rel=0.05)


def test_one_conversation_changes_its_blocks_and_keeps_them(project, opened):
    runtime = opened()
    service = SessionService(runtime)
    before = _fixed(service)

    view = service.set_blocks([*BASICS, "web", "plan"])
    assert view["on"] == [*BASICS, "web", "plan"] and view["own"] and view["preset"] == ""
    assert _names(runtime) == BASIC | {"web_fetch", "update_plan"} | ({"web_search"} & _names(runtime))
    assert runtime.agent.memory is None and "Long-term memory" not in _prompt(runtime)
    assert _fixed(service) < before * 0.75
    state = runtime.session_state
    assert _deserialize_session(_serialize_session(state)).blocks == [*BASICS, "web", "plan"]

    assert service.summary()["blocks"] == [*BASICS, "web", "plan"]
    view = service.set_blocks(None)
    assert service.summary()["blocks"] is None
    assert view["preset"] == "all" and not view["own"] and runtime.agent.memory is not None
    assert _deserialize_session(_serialize_session(state)).blocks is None
    # None of them is not the same as those of the preset.
    service.set_blocks([])
    assert _fixed(service) < before / 2
    service.set_blocks(None)
    assert _fixed(service) == before


def test_a_turn_keeps_the_blocks_it_began_with(opened):
    runtime = opened()
    service = SessionService(runtime)
    offered = []

    class Model:
        context_limit = 128_000
        calls = 0

        def __call__(self, messages, *, tools):
            offered.append({tool["name"] for tool in tools})
            Model.calls += 1
            if Model.calls == 1:
                runtime.agent_idle.clear()
                service.set_blocks(["minimal"])
                yield event(response(calls=[{"name": "ls", "arguments": {}}]))
            else:
                yield event(response(content="done"))

    runtime.agent.llm = runtime.agent._model_turn.llm = Model()
    assert runtime.agent.run("look") == "done"
    assert offered[0] == offered[1] > BASIC and "suggest_blocks" not in offered[0]
    assert runtime.agent.run("again") == "done"
    assert offered[2] == BASIC | {"suggest_blocks"}


def test_a_block_put_on_partway_leaves_the_start_of_the_request_as_it_was(opened):
    runtime = opened()
    service = SessionService(runtime)
    service.set_blocks(["minimal"])
    sent = []

    class Model:
        context_limit = 128_000
        model = "one"
        takes_tool_changes = True

        def __call__(self, request, *, tools):
            sent.append((tools, list(request.messages)))
            yield event(response(content="done"))

    runtime.agent.llm = runtime.agent._model_turn.llm = Model()
    runtime.agent.run("hello")
    service.set_blocks(["minimal", "plan"])
    runtime.agent.run("plan it")
    runtime.agent.run("again")
    (tools, first), (later_tools, second), (_, third) = sent
    assert later_tools == tools and second[0] == first[0]
    assert next(message for message in second if message["role"] == "user") == first[1]
    [change] = [message for message in second if "tools_added" in message]
    assert [tool["name"] for tool in change["tools_added"]] == ["update_plan"]
    assert third[:len(second)] == second
    assert "update_plan" in runtime.agent._tool_names


class _Records:
    """A model that keeps what it was sent."""

    context_limit = 128_000

    def __init__(self, sent, *, takes_tool_changes=True):
        self.sent, self.model, self.takes_tool_changes = sent, "one" if takes_tool_changes else "two", takes_tool_changes

    def __call__(self, request, *, tools):
        self.sent.append((tools, list(request.messages)))
        yield event(response(content="done"))


def _ask(runtime, model, text):
    runtime.agent.llm = runtime.agent._model_turn.llm = model
    assert runtime.agent.run(text) == "done"


def _grown(opened, sent):
    """A conversation that got a block partway, closed again."""
    runtime = opened()
    service = SessionService(runtime)
    service.set_blocks(["minimal"])
    _ask(runtime, _Records(sent), "hello")
    service.set_blocks(["minimal", "plan"])
    _ask(runtime, _Records(sent), "plan it")
    shutdown_runtime(runtime)
    return runtime.session_state.session_id


def test_what_was_put_on_partway_keeps_its_place_after_a_restart(opened):
    sent = []
    again = opened(resume=_grown(opened, sent))
    _ask(again, _Records(sent), "go on")
    _, (tools, before), (later_tools, after) = sent
    assert any("tools_added" in message for message in before)
    assert later_tools == tools and after[:len(before)] == before


def test_a_model_that_takes_tools_only_at_the_start_leaves_their_place_to_the_others(opened):
    sent = []
    runtime = opened(resume=_grown(opened, sent))
    _ask(runtime, _Records(sent, takes_tool_changes=False), "you now")
    _ask(runtime, _Records(sent), "and back")
    _, (tools, before), (all_tools, between), (later_tools, after) = sent
    assert "update_plan" in {tool["name"] for tool in all_tools}
    assert not any("tools_added" in message for message in between)
    assert later_tools == tools and after[:len(before)] == before


def test_plan_mode_brings_the_plan(opened):
    runtime = opened()
    service = SessionService(runtime)
    service.set_blocks(["minimal"])
    service.set_execution_policy(interaction_mode="plan")
    runtime.agent.refresh_tools()
    assert "update_plan" in _names(runtime)
    service.set_execution_policy(interaction_mode="agent")
    runtime.agent.refresh_tools()
    assert _names(runtime) == BASIC


def _in_full(runtime):
    [schema] = [schema for schema in runtime.agent.tool_schemas if schema["name"] == "update_plan"]
    return "steps" in schema["parameters"].get("properties", {})


def test_the_plan_is_looked_up_except_in_plan_mode(opened):
    runtime = opened()
    service = SessionService(runtime)
    assert not _in_full(runtime)
    service.set_execution_policy(interaction_mode="plan")
    runtime.agent.refresh_tools()
    assert _in_full(runtime)
    # Work on the plan follows, and each change of the list costs the prompt cache.
    service.set_execution_policy(interaction_mode="agent")
    runtime.agent.refresh_tools()
    assert _in_full(runtime)


def test_the_plan_alone_does_not_bring_the_tools_to_look_it_up(opened):
    runtime = opened()
    SessionService(runtime).set_blocks(["minimal", "plan"])
    runtime.agent.refresh_tools()
    assert _in_full(runtime) and "tool_search" not in _names(runtime)


def test_the_instructions_of_the_project_come_off(project, opened):
    root, _ = project
    (root / "AGENTS.md").write_text("Use tabs. " * 50, encoding="utf-8")
    runtime = opened()
    service = SessionService(runtime)
    assert "Use tabs." in _prompt(runtime) and runtime.session_state.project_instructions
    view = service.blocks()
    row = next(row for row in view["blocks"] if row["id"] == "project")
    assert [(Path(file["path"]).name, file["personal"]) for file in row["files"]] == [("AGENTS.md", False)]
    assert row["tokens"] >= row["files"][0]["tokens"] > 50 and not row["needs"]
    settings_row = next(row for row in BlockSettings(root).describe()["blocks"] if row["id"] == "project")
    assert settings_row["tokens"] == pytest.approx(row["tokens"], abs=5) and settings_row["files"] == row["files"]

    service.set_blocks([name for name in view["on"] if name != "project"])
    runtime.agent.refresh_tools()
    assert "Use tabs." not in _prompt(runtime) and not runtime.session_state.project_instructions
    # It is still weighed, so the board can show what putting it on costs.
    assert next(row for row in service.blocks()["blocks"] if row["id"] == "project")["tokens"] == row["tokens"]


def test_the_command_shows_and_changes_them(opened):
    service = SessionService(opened())
    shown = ControlAction("blocks")
    assert "memory" in control_text(shown, apply_control(service, shown), service.summary())
    assert apply_control(service, ControlAction("blocks", "coding"))["preset"] == "coding"
    changed = apply_control(service, ControlAction("blocks", "+memory -web"))["on"]
    assert "memory" in changed and "web" not in changed
    with pytest.raises(ValueError, match="unknown block"):
        apply_control(service, ControlAction("blocks", "+wings"))
    assert apply_control(service, ControlAction("blocks", "default"))["preset"] == "all"


def test_the_settings_page_weighs_the_same_blocks_without_a_session(project, opened):
    root, _ = project
    ours, theirs = BlockSettings(root).describe(), opened().session_tools.describe()
    for mine, other in zip(ours["blocks"], theirs["blocks"], strict=True):
        if mine["id"] != "knowledge":  # a session has the tool only with the knowledge base on
            assert mine["tokens"] == pytest.approx(other["tokens"], abs=30), mine["id"]
    assert ours["preset"] == "all" and "knowledge" not in ours["on"]


def test_a_system_without_the_browser_shows_no_cost_for_it(project, monkeypatch):
    monkeypatch.setattr("wright.application.composition.blocks.has_browser", lambda mode: False)
    view = BlockSettings(project[0]).describe()
    browser = next(row for row in view["blocks"] if row["id"] == "browser")
    assert browser["needs"] == "system" and browser["tokens"] == 0
    assert "browser" not in view["on"] and view["preset"] == "all"


def test_a_choice_is_saved_and_turns_on_the_blocks_own_switch(project):
    root, settings = project
    settings(memory={"enabled": False})
    board = BlockSettings(root)
    assert "memory" not in board.describe()["on"]

    view = board.choose("user", ["memory", "knowledge", "web"])
    assert view["on"] == ["memory", "knowledge", "web"]
    # The preset leaves what is off unless asked for.
    settings()
    view = BlockSettings(root).choose("project", ["all"])
    assert view["preset"] == "all" and view["source"] == "project" and "knowledge" not in view["on"]
    # Taking one off and putting it back is the preset again.
    settings(memory={"enabled": False})
    assert "memory" in BlockSettings(root).choose("project", ["memory"])["on"]
    assert "memory" not in BlockSettings(None).describe()["on"]
    settings()
    board.choose("project", ["all"])
    rest = [name for name in view["on"] if name != "web"]
    assert board.choose("project", rest)["preset"] == ""
    assert board.choose("project", [*rest, "web"])["preset"] == "all"
    assert board.choose("project", None)["source"] == "default"


def _row(view, block_id):
    return next(row for row in view["blocks"] if row["id"] == block_id)


def test_the_costs_are_those_of_the_model_that_is_used(project, monkeypatch):
    root, settings = project
    known = BlockSettings(root).describe()
    listed = _row(known, "agents")["tokens"]
    assert known["model"] == "gpt-6-luna"
    # The page says which model, such as that of a preset or of the command line. It needs no key for that.
    monkeypatch.setenv("OPENAI_API_KEY", "")
    settings(llm={"model": ""})
    asked = BlockSettings(root, "gpt-6-luna").describe()
    assert asked["model"] == "gpt-6-luna" and _row(asked, "agents")["tokens"] == listed
    # Without one the rarely used tools count in full, and the page can say so.
    unknown = BlockSettings(root).describe()
    assert unknown["model"] == "" and _row(unknown, "agents")["tokens"] > listed
    assert BlockSettings(root, "from-nowhere").describe()["model"] == ""


def test_a_single_tool_is_switched_off_and_still_listed(project, opened, monkeypatch):
    # Windows has no browser, and without Playwright it has one tool, which says how to install it.
    monkeypatch.setattr("wright.application.composition.toolset.why_unavailable", lambda: "")
    for module in ("blocks", "runtime"):
        monkeypatch.setattr(f"wright.application.composition.{module}.has_browser", lambda mode: True)
    board = BlockSettings(project[0])
    before = _row(board.describe(), "browser")
    view = board.switch_tools(["browser_eval"], False)
    row = _row(view, "browser")
    assert [tool["name"] for tool in row["tools"]] == [tool["name"] for tool in before["tools"]]
    assert {tool["name"]: tool["off"] for tool in row["tools"] if "off" in tool} == {"browser_eval": "browser_eval"}
    assert row["tokens"] < before["tokens"] and "browser" in view["on"]
    assert "browser_eval" not in _names(opened()) and "browser_open" in _names(opened())
    # Some cannot do without another one.
    view = board.switch_tools(["browser_open", "edit"], False)
    assert {tool["off"] for tool in _row(view, "browser")["tools"]} == {"browser_open"}
    assert _row(view, "browser")["needs"] == "tools" and "browser" not in view["on"]
    assert {"name": "notebook_edit", "off": "edit"}.items() <= next(
        tool for tool in _row(view, "git")["tools"] if tool["name"] == "notebook_edit").items()
    assert next(tool for tool in _row(view, "edit")["tools"] if tool["name"] == "edit")["off"] == "edit"

    view = board.switch_tools(["browser_open", "browser_eval", "edit"], True)
    assert _row(view, "browser") == before and settings_service(project[0]).load().tools.disabled == ()


def test_a_tool_shows_what_the_model_is_told(project, opened):
    board = BlockSettings(project[0])
    board.switch_tools(["read"], False)
    told = board.tool("read")
    sent = next(tool for tool in opened().session_tools.prepared.tools if tool.name == "edit")
    assert told["parameters"]["type"] == "object" and not told["on_demand"]
    assert board.tool("edit")["description"] == sent.description
    assert board.tool("create_schedule")["on_demand"]
    with pytest.raises(ValueError, match="unknown tool"):
        board.tool("wings")


def test_the_page_knows_the_kind_of_every_block():
    kinds = json.loads((Path(__file__).parents[1] / "web/src/block-groups.json").read_text(encoding="utf-8"))
    assert kinds == {block.id: block.group for block in BLOCKS}


def test_every_tool_has_a_name_and_a_line_on_the_page():
    copy = json.loads((Path(__file__).parents[1] / "web/src/tool-copy.json").read_text(encoding="utf-8"))
    names = (BUILTIN_TOOL_NAMES - ALWAYS) | BASIC
    for language in ("en", "zh-CN"):
        texts = copy[language]
        assert {key.removesuffix(".hint") for key in texts} == {f"web.tools.each.{name}" for name in names}
        assert all(texts[f"web.tools.each.{name}{part}"] for name in names for part in ("", ".hint"))


def test_the_environment_decides_first(project, monkeypatch):
    monkeypatch.setenv("WRIGHT_BLOCKS", "minimal")
    view = BlockSettings(project[0]).describe()
    assert view["preset"] == "minimal" and view["locked"] == "WRIGHT_BLOCKS"


def test_places_and_groups_of_the_default_are_kept_for_every_project(project):
    root, _ = project
    board = BlockSettings(root)
    came = board.describe()

    def ids(view):
        return [[place["blocks"] for place in column] for column in view["layout"]]

    def every(view):
        return sorted(name for column in ids(view) for blocks in column for name in blocks)

    assert [place["name"] for column in came["layout"] for place in column if place["name"]] == [
        "@files", "@knowledge", "@extensions", "@online",
    ]
    assert every(came) == sorted(BLOCK_IDS) and not came["own_layout"]
    # A block has one place, an unknown one none, and one alone is no group. What is left out goes below the others.
    view = board.arrange([
        [BlockPlace("Look: it  up", ("web", "read", "wings")), BlockPlace("Alone", ("read", "plan"))], [], [BlockPlace("", ("ask", "git"))],
    ])
    assert view["layout"][0][0] == {"name": "Look: it up", "blocks": ("web", "read")}
    assert view["layout"][0][1] == {"name": "", "blocks": ("plan",)} and ids(view)[2][0] == ("ask", "git")
    assert every(view) == sorted(BLOCK_IDS)
    assert view["on"] == came["on"] and view["own_layout"]
    assert BlockSettings(None).describe()["layout"] == view["layout"]
    assert board.arrange(None)["layout"] == came["layout"]


def test_a_block_shows_what_it_adds_to_the_prompt(project):
    root, _ = project
    (root / "AGENTS.md").write_text("Say hello first.")
    board = BlockSettings(root)
    view = board.describe()
    for row in view["blocks"]:
        text = board.prompt(row["id"])["text"]
        assert bool(text) == bool(row["prompt_tokens"]), row["id"]
        if row["id"] in {"project", "skills"}:  # nothing of these is a sentence that was there before
            assert estimate_tokens(text) == pytest.approx(row["prompt_tokens"], abs=10), row["id"]
    assert "Say hello first." in board.prompt("project")["text"]
    # Of what others share it has only its own.
    shell = board.prompt("shell")["text"]
    assert shell.startswith("Always available: shell, shell_output, shell_kill.") and "force-pushing" in shell
    assert "If the tool for a check is not installed" in shell
    assert estimate_tokens(board.prompt("basic")["text"]) == pytest.approx(view["basic"]["prompt_tokens"], abs=5)
    with pytest.raises(ValueError, match="unknown block"):
        board.prompt("wings")


def test_a_preset_asked_for_in_a_conversation_is_only_begun(opened):
    runtime = opened()
    offered = {tool.name: tool for tool in runtime.session_tools.prepared.tools}
    result = offered["suggest_preset"].call({"wish": " Answers letters every Monday "}, None)
    assert result.data["wish"] == "Answers letters every Monday" and "do not say that it is created" in result.data["note"]
    assert offered["suggest_preset"].call({}, None).data["wish"] == ""
    # Alone it would bring along the tools for looking it up.
    SessionService(runtime).set_blocks(["bare"])
    assert "suggest_preset" not in {tool.name for tool in runtime.session_tools.prepared.tools}


def test_a_message_says_which_blocks_it_went_on_with_when_they_are_others():
    first = block_mark([], ["read"], None)
    assert first == {"on": ["read"], "work": ""}
    said = [{"content": "a", "blocks": first}, {"content": "b"}]
    assert block_mark(said, ["read"], None) is None
    assert block_mark(said, ["read", "web"], None, added=True) == {
        "on": ["read", "web"], "work": "", "added": ["web"], "said": True,
    }
    assert block_mark(said, ["web"], {"id": "mail", "name": "Mail"}) == {
        "on": ["web"], "work": "mail", "added": ["web"], "removed": ["read"], "work_name": "Mail",
    }
    # The model does not get it.
    assert for_model({"role": "user", "content": "a", "blocks": first}) == {"role": "user", "content": "a"}
