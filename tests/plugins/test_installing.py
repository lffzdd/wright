"""``wright plugin`` against folders and local repositories."""

import json

import pytest

from wright.application.composition import doctor
from wright.application.composition.plugins import (
    PluginService,
    plugin_language_servers,
)
from wright.infrastructure.config.plugin_list import plugin_folders, plugins_dir
from wright.infrastructure.storage.plugin_download import repository_url
from wright.interfaces.cli.plugins import run_plugin_command

HOOKS = {"hooks/hooks.json": {"hooks": {"pre_tool_use": [{"command": ["check", "${CLAUDE_PLUGIN_ROOT}"]}]}}}


def _list(capsys):
    capsys.readouterr()
    assert run_plugin_command(["list", "--json"]) == 0
    return {row["name"]: row for row in json.loads(capsys.readouterr().out)}


def test_a_folder_is_used_where_it_is(home, make, capsys):
    root = make()
    assert run_plugin_command(["install", str(root)]) == 0
    assert "/release:notes" in capsys.readouterr().out
    assert root.resolve() in [path.resolve() for path in plugin_folders()]
    make(**{"skills/more/SKILL.md": "---\nname: more\ndescription: d\n---\nb"})
    assert _list(capsys)["release"]["skills"] == ["release:more", "release:notes"]
    assert run_plugin_command(["install", str(root)]) == 1
    assert "already installed" in capsys.readouterr().err
    assert run_plugin_command(["remove", "release"]) == 0
    assert (root / "skills").is_dir() and _list(capsys) == {}


def test_a_repository_is_copied_updated_and_removed(home, make, commit, capsys):
    root = make()
    address = commit(root)
    assert run_plugin_command(["install", address]) == 0
    first = _list(capsys)["release"]
    copy = plugins_dir() / "content" / "release"
    assert (copy / "skills").is_dir() and not (copy / ".git").exists() and len(first["commit"]) == 40
    assert run_plugin_command(["update"]) == 0 and "current" in capsys.readouterr().out

    (root / "skills" / "notes" / "SKILL.md").unlink()
    make(**{"skills/notes/SKILL.md": "---\nname: notes\ndescription: Better notes\n---\nb"})
    commit(root)
    assert run_plugin_command(["disable", "release"]) == 0 and run_plugin_command(["update", "release"]) == 0
    second = _list(capsys)["release"]
    assert second["commit"] != first["commit"] and second["enabled"] is False
    assert "Better notes" in (copy / "skills" / "notes" / "SKILL.md").read_text()
    assert run_plugin_command(["remove", "release"]) == 0 and not copy.exists()
    assert not [path for path in plugins_dir().iterdir() if path.name.startswith(".fetch")]


def test_programs_outside_the_sandbox_need_a_yes(home, make, commit, capsys):
    root = make(**HOOKS)
    address = commit(root)
    assert run_plugin_command(["install", address]) == 1
    told = capsys.readouterr()
    # Where it will run, not where it was fetched to.
    assert str(plugins_dir() / "content" / "release") in told.out and "--yes" in told.err
    assert _list(capsys) == {}
    assert run_plugin_command(["install", address, "--yes"]) == 0

    # An update that runs the same programs asks nothing; one with another program does.
    make(**HOOKS, **{"skills/notes/SKILL.md": "---\nname: notes\ndescription: v2\n---\nb"})
    commit(root)
    assert run_plugin_command(["update"]) == 0
    before = _list(capsys)["release"]["commit"]
    make(**{"hooks/hooks.json": {"hooks": {"pre_tool_use": [{"command": ["other"]}]}}})
    commit(root)
    assert run_plugin_command(["update"]) == 1 and _list(capsys)["release"]["commit"] == before


def test_one_of_several_plugins_of_a_list(home, make, commit, tmp_path, capsys):
    market = tmp_path / "market"
    make("one", root=market / "plugins" / "one")
    make("two", root=market / "plugins" / "two")
    far = commit(make("far"))
    (market / ".claude-plugin").mkdir()
    (market / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"name": "m", "plugins": [
        {"name": "one", "source": "./plugins/one"}, {"name": "two", "source": "./plugins/two"},
        {"name": "far", "source": {"source": "url", "url": far}}, {"name": "out", "source": "../sources/far"},
    ]}))
    address = commit(market)
    assert run_plugin_command(["install", address]) == 1 and "far, one, out, two" in capsys.readouterr().err
    assert run_plugin_command(["install", address, "two"]) == 0 and run_plugin_command(["install", address, "far"]) == 0
    assert run_plugin_command(["install", address, "out"]) == 1
    assert set(_list(capsys)) == {"two", "far"}
    assert run_plugin_command(["update"]) == 0 and "current" in capsys.readouterr().out


@pytest.mark.parametrize("source", ["--upload-pack=x", "ext::sh -c x", "http://plain.test/x", "missing"])
def test_other_sources_are_refused(home, source):
    with pytest.raises(ValueError):
        repository_url(source)


def test_short_and_full_addresses():
    assert repository_url("owner/repo.name") == "https://github.com/owner/repo.name"
    assert repository_url("git@host.test:a/b.git") == "git@host.test:a/b.git"


def test_a_language_server_needs_no_yes_but_its_program(home, make):
    entry = {"command": "surely-not-installed", "extensionToLanguage": {".x": "x"}}
    root = make(**{".lsp.json": {"x": entry, "sh": {**entry, "command": "git"}}})
    service = PluginService()
    outcome = service.install(str(root))
    assert outcome["status"] == "installed"  # it runs in the sandbox
    [row] = service.rows()
    assert row["language_servers"] == ["x", "sh"] and row["programs"] == []
    assert [problem for problem in row["problems"] if "language server" in problem] == [
        "language server x: surely-not-installed is not installed or not in PATH"]
    assert [server.name for server in plugin_language_servers()] == ["release:x", "release:sh"]
    service.set_enabled("release", False)
    assert plugin_language_servers() == []


def test_a_server_that_the_sandbox_cannot_run_is_named_and_not_started(home, make, monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    root = make(**{".lsp.json": {"swift": {"command": "sourcekit-lsp", "extensionToLanguage": {".swift": "swift"}}}})
    service = PluginService()
    service.install(str(root))
    assert "language server swift: it needs a service of macOS" in "\n".join(service.rows()[0]["problems"])
    assert plugin_language_servers() == []


def test_doctor_names_what_a_plugin_cannot_do_here(home, make, tmp_path):
    hook = {"hooks": [{"type": "prompt", "prompt": "Is this safe?"}]}
    root = make(**{
        "hooks/hooks.json": {"hooks": {"PreToolUse": [hook]}},
        ".lsp.json": {"x": {"command": "surely-not-installed", "extensionToLanguage": {".x": "x"}}},
    })
    PluginService().install(str(root))
    found = [line for status, line in doctor._plugins(tmp_path) if status == doctor.WARNING]
    assert len(found) == 2 and "surely-not-installed" in found[0] and "hook" in found[1]
