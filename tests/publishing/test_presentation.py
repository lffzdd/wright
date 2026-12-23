"""How the approval reads in each terminal interface, and that scripts cannot give it."""

import asyncio
import io
import json

import pytest
from rich.console import Console
from textual.app import App

from tests.responses import response
from tests.runtime_helpers import posix_only
from tests.test_oneshot import once  # noqa: F401 - fixture
from wright.interfaces.cli.console_renderer import ConsoleRenderer
from wright.interfaces.i18n import set_locale
from wright.interfaces.rendering.publication import publication_lines
from wright.interfaces.tui.modals import PermissionModal
from wright.interfaces.tui.styles import APP_CSS

PULL_REQUEST = {
    "kind": "pull_request", "remote": "origin", "url": "git@github.com:team/app.git", "configured_url": "gh:team/app",
    "branch": "feature", "new_branch": False, "commit": "a" * 40, "commit_count": 3,
    "commits": [{"sha": "a" * 40, "subject": "add [bold]it[/bold]"}], "repository": "github.com/team/app",
    "base": "main", "head": "team:feature", "title": "Add it", "body": "First line\nLast line", "draft": True,
}


@pytest.fixture(autouse=True)
def english():
    set_locale("en")
    yield
    set_locale("en")


@pytest.mark.parametrize(("locale", "labels"), [
    ("en", ("Remote", "Branch", "Commits: 3", "and 2 older ones", "Repository", "Title: Add it", "Opens as a draft")),
    ("zh-CN", ("远程仓库", "分支", "提交数: 3", "另有 2 个更早的提交", "仓库", "标题: Add it", "以草稿创建")),
])
def test_every_field_in_the_interface_language(locale, labels):
    set_locale(locale)
    text = publication_lines(PULL_REQUEST)
    for part in (*labels, "git@github.com:team/app.git", "gh:team/app", "a" * 40, "main", "team:feature", "Last line"):
        assert part in text


def test_console_prints_repository_text_literally():
    output = io.StringIO()
    renderer = ConsoleRenderer()
    renderer._console = Console(file=output, width=200)
    renderer.present_permission({
        "tool_name": "create_pull_request", "subject": "gh pr create", "preview": "plain text", "publication": PULL_REQUEST,
    })
    assert "[bold]it[/bold]" in output.getvalue() and "Last line" in output.getvalue()


def test_a_long_text_leaves_the_buttons_on_screen():
    long = {**PULL_REQUEST, "body": "line\n" * 300}
    modal = PermissionModal("create_pull_request", subject="gh pr create", publication=long, choices=(
        {"id": "allow_once", "label": "Allow once"}, {"id": "deny", "label": "Deny"}))

    class Host(App):
        CSS = APP_CSS

    async def show():
        app = Host()
        async with app.run_test(size=(100, 40)) as pilot:
            app.push_screen(modal)
            await pilot.pause()
            button = modal.query_one("#choice-allow_once")
            assert modal.query_one("#dialog").region.contains_region(button.region)
            assert modal.query_one(".dialog-details").max_scroll_y > 0

    asyncio.run(show())


@posix_only
def test_a_script_run_cannot_push_by_default(once, lab):  # noqa: F811
    push = {"name": "git_push", "arguments": {}}
    code, out, err, _model = once("-p", "push it", "--workspace", str(lab.work),
                                 replies=[response(calls=[push]), response(content="not pushed")])
    assert "not pushed" in out, json.dumps([code, err])
    assert "nobody to approve it: git_push" in err
    assert not lab.contacted and "refs/heads/feature" not in lab.heads()


@posix_only
def test_a_script_run_with_bypass_pushes_to_its_own_repository(once, lab):  # noqa: F811
    push = {"name": "git_push", "arguments": {}}
    code, out, err, _model = once("-p", "push it", "--workspace", str(lab.work), "--permission-mode", "bypass",
                                 replies=[response(calls=[push]), response(content="pushed")])
    assert code == 0 and "pushed" in out, json.dumps([code, err])
    assert "refs/heads/feature" in lab.heads()
