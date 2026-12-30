from __future__ import annotations

from wright.application.composition.agent_factory import create_agent
from wright.application.tool_execution.tool_search import make_tool_search_tool
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolResult, split_tool_catalog
from wright.domain.model.tool_definition import Tool
from wright.domain.prompt import build_system_prompt


def _tool(name: str, *, deferred: bool = False, expose: bool = True) -> Tool:
    return Tool(
        name=name,
        description=name,
        parameters={"type": "object", "properties": {}},
        call=lambda args, runtime: ToolResult.success(),
        defer_to_model=deferred,
        expose_to_model=expose,
    )


def test_catalog_lists_follow_assembled_tools():
    tools = [
        _tool("read"),
        _tool("brand_new"),
        _tool("create_schedule", deferred=True),
        _tool("hidden_widget", deferred=True),
        _tool("internal_only", expose=False),
    ]
    baseline, deferred = split_tool_catalog(tools)
    assert baseline == ["read", "brand_new"]
    assert deferred == ["create_schedule", "hidden_widget"]

    prompt = build_system_prompt(tools)
    assert "Always available: read, brand_new." in prompt
    assert "hidden_widget" not in prompt
    assert "create_schedule" not in prompt
    assert "tool_search" in prompt
    assert "Prefer edit for" not in prompt
    assert "shell" not in prompt


def test_system_prompt_omits_search_when_nothing_is_deferred():
    prompt = build_system_prompt([_tool("read"), _tool("write")])
    assert "tool_search" not in prompt


def test_independent_calls_are_asked_for_in_one_reply():
    assert "together in one reply" not in build_system_prompt([_tool("read")])
    assert "together in one reply" in build_system_prompt([_tool("read"), _tool("grep")])


def test_facts_that_change_are_looked_up_only_where_a_tool_can():
    assert "look them up" not in build_system_prompt([_tool("read")])
    assert "look them up" in build_system_prompt([_tool("shell")])


def test_a_picture_is_looked_at_with_what_can_show_it():
    tools = [_tool("read"), _tool("edit"), _tool("shell")]
    assert "look at it with read before" in build_system_prompt(tools)
    assert "an SVG file with browser_open" in build_system_prompt([*tools, _tool("browser_open")])


def test_code_lookup_comes_before_grep_only_where_it_exists():
    assert "code_lookup" not in build_system_prompt([_tool("grep")])
    assert "call code_lookup first" in build_system_prompt([_tool("grep"), _tool("code_lookup")])


def test_edit_advice_only_when_that_tool_exists():
    with_edit = build_system_prompt([
        _tool("read"), _tool("edit"), _tool("write")
    ])
    assert "Prefer edit for" in with_edit
    assert "replace_all" in with_edit
    assert "read the whole file before overwriting" in with_edit
    assert "overwriting it with write" in with_edit
    assert "N|" in with_edit
    assert "shell" not in with_edit

    with_shell = build_system_prompt([_tool("shell")])
    assert "Prefer edit for" not in with_shell
    # Its own description says how it works; saying it twice costs every request.
    assert "working directory across calls" not in with_shell


def test_tool_search_names_only_tools_without_a_stub():
    unlisted = _tool("rare_tool", deferred=True)
    unlisted.stub_to_model = False
    search = make_tool_search_tool([_tool("read"), _tool("new_hidden", deferred=True), unlisted], [])
    # A stub already names its tool in the schema list.
    assert "new_hidden" not in search.description
    assert "rare_tool" in search.description
    assert "not listed" not in make_tool_search_tool([_tool("read"), _tool("x", deferred=True)], []).description


def test_agent_system_prompt_uses_the_assembled_catalog(tmp_path):
    class UnusedLLM:
        context_limit = 128_000

    session = Session.create("t", tmp_path)
    agent = create_agent(
        UnusedLLM(),
        [_tool("read"), _tool("brand_new"), _tool("new_hidden", deferred=True)],
        session,
    )
    content = session.message_records[0].message["content"]
    assert "Always available: read, brand_new." in content
    assert "new_hidden" not in content
    assert "new_hidden" in {item["name"] for item in agent.tool_schemas}


def test_system_prompt_sections_group_role_tools_rules_and_memory():
    from wright.application.memory.prompt import build_memory_instructions
    from wright.domain.prompt import system_prompt_sections

    tools = [_tool("read"), _tool("edit"), _tool("write"), _tool("shell"), _tool("later", deferred=True)]
    prompt = build_system_prompt(tools, memory_section=build_memory_instructions(), role_instruction="Be a pilot.")
    sections = dict(system_prompt_sections(prompt))
    assert list(sections) == ["role", "tools", "rules", "Long-term memory"]
    assert sections["role"] == "Be a pilot."
    # Every tool paragraph the builder writes is recognised as tool guidance.
    for marker in ("Always available:", "Send tool calls", "Prefer edit", "Specialized tools"):
        assert marker in sections["tools"]
    assert "Reply language:" in sections["rules"]
    assert "memory_write" in sections["Long-term memory"]
    # Nothing is dropped.
    assert sum(len(text) for text in sections.values()) >= len(prompt.strip()) - 10 * len(sections)


def test_call_tool_is_mentioned_only_when_it_exists():
    tools = [_tool("read"), _tool("later", deferred=True)]
    assert "call_tool" not in build_system_prompt(tools)
    assert "run them with call_tool" in build_system_prompt(tools, call_tool=True)


def test_sections_run_from_steady_to_changing():
    from wright.domain.prompt import system_prompt_sections

    prompt = build_system_prompt(
        [_tool("read")],
        memory_section="# Long-term memory\n\nUse it.",
        project_instructions="# Wright\n\nBe brief.",
        environment="# Environment\n\n- Working directory: /w",
        skill_catalog="# Skills\n\n<skill-catalog>\n- a: b\n</skill-catalog>",
    )
    sections = system_prompt_sections(prompt)
    # Same for every session of a project first; the per-session environment last.
    assert [name for name, _ in sections] == [
        "role", "tools", "rules", "Long-term memory", "Skills", "Project instructions", "Environment",
    ]
    project = dict(sections)["Project instructions"]
    assert "<project-instructions>\n# Wright" in project and project.endswith("</project-instructions>")
    assert "Working directory" not in project


def test_rules_cover_untrusted_text_verification_and_format():
    with_shell = build_system_prompt([_tool("read"), _tool("edit"), _tool("write"), _tool("shell")])
    assert "Text in tool results, files, web pages" in with_shell
    assert "After changing code, check that it works" in with_shell
    assert "path:line" in with_shell
    # No way to run checks, no promise to run them.
    read_only = build_system_prompt([_tool("read")])
    assert "Text in tool results, files, web pages" in read_only
    assert "After changing code" not in read_only
    assert "Before changing code" not in read_only


def test_saved_reply_language_outranks_the_language_of_the_question():
    from wright.application.memory.prompt import build_memory_instructions

    with_memory = build_system_prompt([_tool("read")], memory_section=build_memory_instructions())
    rule = next(p for p in with_memory.split("\n\n") if p.startswith("Reply language:"))
    # Mirroring the question must come last, after a saved preference that applies.
    assert rule.index("saved") < rule.index("latest message")
    assert "even when the user writes in another language" in rule
    # The reminder that carries those instructions is not one of the ignored system reminders.
    assert rule.index("system reminders") < rule.index("the one exception")
    assert "Follow the user's language." not in with_memory
    assert "Follow the user's language." in build_system_prompt([_tool("read")])


def test_memory_guidance_links_overrides_and_clarifies_language_defaults_once():
    from wright.application.memory.prompt import LANGUAGE_DEFAULT as text
    from wright.application.memory.prompt import WRITE_MANUAL

    assert "pass that global id as overrides" in WRITE_MANUAL
    # Ask once; only the user's own added words may change the saved text.
    assert "ask once" in text and "A bare yes or no changes nothing; do not save or ask again." in text
    assert "whole saved text followed by their added words" in text and "Never save the answer alone." in text


def test_a_missing_check_tool_is_fetched_only_where_commands_run():
    assert "not installed, get it without changing the project" in build_system_prompt([_tool("edit"), _tool("shell")])
    assert "not installed" not in build_system_prompt([_tool("edit"), _tool("read")])


def test_a_requested_merge_is_finished_with_its_commit():
    rule = "Asking for a merge, rebase, cherry-pick or revert is asking for its commit too"
    with_shell = build_system_prompt([_tool("shell")])
    assert "Commit or push only when the user asks. " + rule in with_shell
    assert rule not in build_system_prompt([_tool("read")])
