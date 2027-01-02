"""Tools that join or leave a conversation partway keep what was sent before as it was."""

import json

import httpx
import pytest
from openai import OpenAI

from wright.application.agent.context import ContextBuilder, ContextCompactor
from wright.application.agent.tool_changes import follow_tools
from wright.application.workspace.context_usage import classify_context, context_detail
from wright.application.workspace.sent_request import SentRequest
from wright.domain.model.llm import ModelRequest
from wright.domain.model.llm.anthropic_adapter import (
    MessagesAdapter,
    takes_tool_changes,
)
from wright.domain.model.llm.tool_changes import gpt_takes_changes, with_tools_upfront
from wright.domain.model.session import MessageRecord
from wright.domain.model.session.request_places import (
    tools_from_stored,
    tools_to_stored,
)
from wright.infrastructure.llm.llm import LLMClient

HEAD = "You are helpful.\n\nAlways available: read.\n\nKeep it short.\n\n# Environment\n\n- Date: today\n"


def _tool(name, about="Does it."):
    return {"name": name, "description": about, "parameters": {"type": "object", "properties": {}}}


def _record(name, role, content="text", source="user_input", **more):
    return MessageRecord(id=name, message={"role": role, "content": content, **more}, source=source)


TALK = [_record("u1", "user"), _record("a1", "assistant"), _record("u2", "user")]


def _follow(before, tools, prompt=HEAD, records=TALK, way="client", midway=True):
    return follow_tools(before, records, [_tool(name) if isinstance(name, str) else name for name in tools], prompt,
                        way=way, midway=midway)


def _names(state):
    return [tool["name"] for tool in state.tools]


def test_a_new_tool_follows_the_newest_message_and_stays_there():
    start = _follow(None, ["read"], records=TALK[:1])
    grown = HEAD.replace("read.", "read, shell.").replace("Keep it", "shell keeps its directory.\n\nKeep it").replace(
        "- Date: today", "- Date: today\n- Installed: git")
    added = _follow(start, ["read", "shell"], grown)
    assert (added.tools, added.prompt) == (start.tools, start.prompt)
    [change] = added.changes
    assert change.after == "u2" and [tool["name"] for tool in change.message["tools_added"]] == ["shell"]
    said = change.message["content"]
    assert "shell keeps its directory." in said and "- Installed: git" in said
    assert "Keep it short" not in said and "Always available" not in said and "- Date" not in said

    later = [*TALK, _record("a2", "assistant"), _record("u3", "user")]
    assert _follow(added, ["read", "shell"], grown, later) == added


def test_a_later_addition_does_not_read_as_all_there_is():
    # "Available from here on: ask" made a model deny the tools it got before that.
    state = _follow(_follow(_follow(None, [_tool("read")]), [_tool("read"), _tool("web")]),
                    [_tool("read"), _tool("web"), _tool("ask")])
    assert [change.message["content"] for change in state.changes] == [
        "Your tools or instructions changed at this point of the conversation. "
        f"Added to the tools you already have, which all stay available: {name}." for name in ("web", "ask")
    ]
    swapped = _follow(state, [_tool("read"), _tool("ask"), _tool("shell")]).changes[-1].message["content"]
    assert "Added to the tools you already have: shell." in swapped
    assert "No longer available, do not call them: web." in swapped


def test_a_tool_leaves_and_comes_back():
    start = _follow(None, ["read", "shell"])
    left = _follow(start, ["read"])
    assert left.changes[0].message["tools_removed"] == ["shell"] and "shell" in _names(left)
    back = _follow(left, ["read", "shell"])
    assert [tool["name"] for tool in back.changes[1].message["tools_added"]] == ["shell"]
    changed = _follow(back, ["read", _tool("shell", "Otherwise.")])
    assert changed.changes[2].message["tools_added"] == [_tool("shell", "Otherwise.")]


def test_instructions_of_the_project_change_where_they_stand():
    with_rules = HEAD.replace("# Environment", "# Project instructions\n\n<project-instructions>\nUse tabs.\n</project-instructions>\n\n# Environment")
    start = _follow(None, ["read"], with_rules)
    other = _follow(start, ["read"], with_rules.replace("tabs", "spaces"))
    assert "Use spaces." in other.prompt and "tabs" not in other.prompt and not other.changes
    assert "Use tabs" not in _follow(start, ["read"]).prompt
    # Put on partway they are said there, and once.
    joined = _follow(_follow(None, ["read"]), ["read"], with_rules)
    assert joined.prompt == HEAD and "Use tabs." in joined.changes[0].message["content"]
    assert _follow(joined, ["read"], with_rules) == joined
    assert "no longer apply: Project instructions" in _follow(joined, ["read"]).changes[1].message["content"]


@pytest.mark.parametrize("why", ["first message", "summary", "other way", "not taken"])
def test_everything_starts_over_when_nothing_is_lost(why):
    start = _follow(None, ["read"])
    records, options = TALK, {}
    if why == "first message":
        records = TALK[:1]
    elif why == "summary":
        records = [_record("s", "user", source="compact_summary"), *TALK]
    elif why == "other way":
        options = {"way": "reference"}
    else:
        options = {"midway": False}
    fresh = _follow(start, ["read", "shell"], records=records, **options)
    assert _names(fresh) == ["read", "shell"] and not fresh.changes


def test_it_is_the_same_once_saved_and_what_cannot_be_read_begins_anew():
    state = _follow(_follow(None, ["read"]), ["read", "shell"], HEAD + "\n# Skills\n\n- one\n")
    saved = json.loads(json.dumps(tools_to_stored({"client": state})))
    assert state.changes and tools_from_stored(saved) == {"client": state}
    assert tools_from_stored(None) == tools_from_stored([1]) == {}
    assert tools_from_stored({"client": {"key": []}, "": 3, "reference": saved["client"]}) == {"reference": state}


def test_a_rewind_takes_the_change_back_with_its_message():
    added = _follow(_follow(None, ["read"]), ["read", "shell"])
    again = [*TALK[:2], _record("u9", "user")]
    moved = _follow(added, ["read", "shell"], records=again)
    assert [change.after for change in moved.changes] == ["u9"]


def _suggest(*names):
    return {"name": "suggest_blocks", "description": ", ".join(names), "parameters": {
        "properties": {"blocks": {"items": {"enum": list(names)}}}}}


def test_the_offer_of_missing_blocks_is_not_said_again_when_it_gets_shorter():
    start = _follow(None, ["read", _suggest("web", "shell")])
    assert not _follow(start, ["read", _suggest("web")]).changes and not _follow(start, ["read"]).changes
    assert _follow(start, ["read", _suggest("web", "shell", "git")]).changes


def _view():
    state = _follow(_follow(None, ["read"]), ["read", "shell", "mcp__box__get"], HEAD + "\n# Skills\n\n- one\n")
    records = [_record("s", "system", source="system_prompt"), *TALK]
    return ContextBuilder(ContextCompactor()).build(
        records, tools=state.tools, tool_changes=state.changes, system_prompt=state.prompt,
    )


def test_openai_gets_additional_tools_and_the_view_shows_them_in_their_place():
    view = _view()
    sent = SentRequest({"transport": "responses", "tools_midway": True})
    body = sent.body(view.messages, view.tools)
    assert [tool["name"] for tool in body["tools"]] == ["read"]
    *_, added, note = body["input"]
    assert added["type"] == "additional_tools" and [tool["name"] for tool in added["tools"]] == ["shell", "mcp__box__get"]
    assert note["role"] == "developer" and "# Skills" in note["content"][0]["text"]

    report = classify_context(view, detail=True, sent=sent)
    items = sorted((item for entry in report["categories"] for item in entry["items"]), key=lambda item: item["seq"])
    assert [item["label"] for item in items][-3:] == ["shell", "box", "Added instructions"]
    assert len({item["id"] for item in items}) == len(items)
    assert report["used"] == view.estimated_tokens - view.output_reserve_tokens
    assert context_detail(report, category="tool_schemas")["category"]["count"] == 2


def test_claude_gets_them_in_a_system_message_after_the_users_turn():
    view = _view()
    later = [*view.messages, {"role": "user", "content": "and this"}, {"role": "assistant", "content": "ok"},
             {"role": "user", "content": "go on"}, {"role": "system", "content": "x", "tools_added": [], "tools_removed": ["read"]}]
    system, turns = MessagesAdapter(str).encode_request(later)
    assert len(system) == 1 and [turn["role"] for turn in turns] == [
        "user", "assistant", "user", "system", "assistant", "user", "system"]
    assert [block["type"] for block in turns[3]["content"]] == ["tool_addition", "tool_addition", "text"]
    assert turns[3]["content"][0]["tool"]["definition"]["name"] == "shell"
    assert turns[6]["content"][0] == {"type": "tool_removal", "tool": {"type": "tool_reference", "name": "read"}}
    # Only what the user's turn holds is marked, never the change itself.
    assert "cache_control" in turns[5]["content"][-1]


def test_for_others_all_of_it_goes_to_the_start():
    view = _view()
    messages, tools = with_tools_upfront(view.messages, view.tools)
    assert [tool["name"] for tool in tools] == ["read", "shell", "mcp__box__get"]
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "user"]
    assert "# Skills" in messages[0]["content"]
    assert SentRequest({"transport": "chat"}).body(view.messages, view.tools)["tools"][1]["function"]["name"] == "shell"


@pytest.mark.parametrize("name,takes", [("gpt-6-luna", True), ("gpt-5.4-mini", True), ("gpt-5.3", False), ("o5", False)])
def test_which_gpt_models_take_them(name, takes):
    assert gpt_takes_changes(name) is takes


@pytest.mark.parametrize("name,takes", [("claude-opus-4-8", True), ("claude-sonnet-5-6", True), ("claude-sonnet-4-6", False)])
def test_which_claude_models_take_them(name, takes):
    assert takes_tool_changes(name) is takes


def test_a_refusal_sends_them_at_the_start_from_then_on():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        refused = any(item.get("type") == "additional_tools" for item in bodies[-1]["input"])
        return httpx.Response(400, json={"error": {"message": "Unknown item type additional_tools" if refused else "enough"}})

    host = "https://api.openai.com/v1"
    client = LLMClient(host, "test-key", "gpt-6-luna", max_attempts=1, transport="responses")
    client.client.close()
    client.client = OpenAI(base_url=host, api_key="test-key", max_retries=0,
                           http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    view, told = _view(), []
    request = ModelRequest(messages=tuple(view.messages), tools=view.tools, metadata={"on_sent": told.append})
    assert client.takes_tool_changes and client.describe_request(request)["tools_midway"]
    with pytest.raises(Exception, match="enough"):
        list(client(request))
    client.client.close()
    assert [len(body["tools"]) for body in bodies] == [1, 3] and not client.takes_tool_changes
    for body, described in zip(bodies, told, strict=True):
        shown = SentRequest(described).body(view.messages, view.tools)
        assert (shown["input"], shown["tools"]) == (body["input"], body["tools"])
