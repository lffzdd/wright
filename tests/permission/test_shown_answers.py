"""Which answers a terminal shows at once, from the requests the permission service really makes."""

from __future__ import annotations

import sys

import pytest

from tests.permission import test_start_permissions as starting
from wright.interfaces.acp.updates import permission_options
from wright.interfaces.rendering.permission import (
    answer_text,
    arrange_choices,
    request_rows,
)

start = starting.start


@pytest.fixture
def asked(start):
    """The first request a tool call leads to, as the interfaces receive it."""

    def ask(name, **arguments):
        session = starting._open(start("--permission-mode", "default"))
        requests = []

        def see(event):
            if event.type == "interaction.requested":
                requests.append(event.payload)
                session.service.respond_interaction("answer", event.payload["request_id"], "deny")

        session.publisher.add_listener(see)
        starting._call(start, session, name, **arguments)
        return requests[0]

    ask.project = start.project
    return ask


def _shown(request):
    main, more = arrange_choices(request)
    offered = [choice["id"] for choice in request["choices"]]
    assert sorted(choice["id"] for choice in (*main, *more)) == sorted(offered)  # none is lost
    assert main[0]["id"] == "allow_once" and "deny" in [choice["id"] for choice in main]
    assert not [choice for choice in main if choice["lifetime"] == "user"] or not more
    return [answer_text(choice, request["cwd"]) for choice in main]


@pytest.mark.skipif(sys.platform == "win32", reason="PowerShell has a command of its own called sort")
def test_a_command_offers_its_program(asked):
    request = asked("shell", command="sort -o out.txt in.txt")
    assert _shown(request) == [
        "Allow once", "Allow sort with any arguments in this conversation", "Allow sort with any arguments in this project", "Deny",
    ]
    options = permission_options(request)
    assert [option["kind"] for option in options] == ["allow_once", "allow_always", "reject_once"]
    assert "sort (any arguments" in options[1]["name"]  # the program it is bound to


@pytest.mark.parametrize("folder", ["", "src/", "a/b/c/d/e/"])
def test_an_edit_offers_all_edits_in_the_project(asked, folder):
    (asked.project / folder).mkdir(parents=True, exist_ok=True)
    request = asked("write", file=f"{folder}a.py", content="x")
    assert _shown(request) == [
        "Allow once", "Allow all edits in this project for this conversation", "Always allow all edits in this project", "Deny",
    ]
    assert [option["kind"] for option in permission_options(request)] == ["allow_once", "allow_always", "reject_once"]
    if folder == "src/":
        rest = [answer_text(choice, request["cwd"]) for choice in arrange_choices(request)[1]]
        assert "Allow edits to everything in src/ in this conversation" in [text.replace("\\", "/") for text in rest]


def test_allowing_all_edits_covers_every_folder_and_nothing_else(start):
    session = starting._open(start("--permission-mode", "default"))
    for folder in ("a/b/c/d/e", "docs"):
        (start.project / folder).mkdir(parents=True)
    asked = []

    def answer(event):
        if event.type == "interaction.requested":
            asked.append(event.payload["tool_name"])
            quick = next((choice["id"] for choice in arrange_choices(event.payload)[0] if choice.get("whole_project")), "deny")
            session.service.respond_interaction("answer", event.payload["request_id"], quick)

    session.publisher.add_listener(answer)
    starting._call(start, session, "write", file="a/b/c/d/e/one.py", content="1")
    starting._call(start, session, "write", file="docs/two.md", content="2")
    assert asked == ["write"] and (start.project / "docs/two.md").read_text() == "2"
    starting._call(start, session, "write", file=str(start.project.parent / "outside.txt"), content="3")
    starting._call(start, session, "shell", command="sort -o out.txt docs/two.md")
    assert asked == ["write", "write", "shell"] and not (start.project.parent / "outside.txt").exists()


def test_the_place_of_a_file_is_not_told_twice(asked):
    rows = dict(request_rows(asked("write", file="a.py", content="x")))
    assert rows["Subject"] == "a.py" and "Resources" not in rows


def test_a_command_that_goes_online_offers_the_network(asked):
    likely = _shown(asked("shell", command="ssh example.com uptime"))
    assert likely[1] == "Allow this command with network access"
    requested = _shown(asked("shell", command="./deploy", network=True))
    assert requested[1:3] == [
        "Allow sandboxed commands to go online in this conversation", "Allow sandboxed commands to go online in this project",
    ]


def _choice(ident, kind, lifetime="session", **more):
    return {"id": ident, "label": ident, "scope": "", "lifetime": lifetime, "resource_kind": kind, **more}


def test_a_file_outside_the_project_is_offered_before_its_folder():
    request = {"risk_flags": ["path_outside_scope"], "choices": [
        _choice("allow_once", "invocation", "once"),
        _choice("allow_session_directory_read", "directory", operations=["file_read"]),
        _choice("allow_session_rule", "file", operations=["file_read"]),
        _choice("allow_user_rule", "file", "user", operations=["file_read"]),
        _choice("deny", "invocation", "once"),
    ]}
    main, more = arrange_choices(request)
    assert [choice["id"] for choice in main] == ["allow_once", "allow_session_rule", "deny"]
    assert len(more) == 2


def test_a_single_other_answer_is_shown_instead_of_hidden():
    host = [_choice(f"allow_{lifetime}_network_host", "network_host", lifetime, scope="a.example:443") for lifetime in ("session", "project", "user")]
    main, more = arrange_choices({"choices": [_choice("allow_once", "invocation", "once"), *host, _choice("deny", "invocation", "once")]})
    assert more == [] and [choice["id"] for choice in main][-1] == "deny"
    assert answer_text(main[3]) == "Allow a.example:443 in all projects"


@pytest.mark.parametrize(("kind", "resource", "text"), [
    ("command", {"argv": ["C:\\Python\\python.EXE"], "command_match": "executable"}, "Allow python with any arguments in this conversation"),
    ("command", {"argv": ["/usr/bin/git", "status"], "command_match": "argv_prefix"}, "Allow any “git status …” command in this conversation"),
    ("command", {"argv": ["/a/x"], "programs": ["/a/x", "/a/y"], "command_match": "executable"}, "Allow x, y with any arguments in this conversation"),
    ("tool", {"tool_name": "mcp__github__*"}, "Allow every tool of github in this conversation"),
])
def test_an_answer_reads_as_a_sentence(kind, resource, text):
    assert answer_text(_choice("allow_session_rule", kind, resource=resource)) == text
