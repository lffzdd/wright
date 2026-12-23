"""A plugin written for Claude Code is read as it is; what cannot be used is named and costs nothing else."""

import json

from tests.plugins.conftest import AGENT
from wright.infrastructure.storage.plugin_files import read_plugin
from wright.infrastructure.tools.mcp_client import parse_mcp_servers


def _read(root, tmp_path, entry=None):
    return read_plugin(root, entry or {}, tmp_path / "data")


def test_every_part_carries_the_name_of_the_plugin(make, tmp_path):
    root = make(**{
        "commands/ship.md": "---\ndescription: Ship: now\nallowed-tools: Bash(git *), Read\n---\nShip $ARGUMENTS on !`git branch`.",
        "agents/counter.md": AGENT, "commands/README.md": "# not a command",
        ".mcp.json": {"mcpServers": {"release": {"command": "${CLAUDE_PLUGIN_ROOT}/serve", "args": ["${NOT_SET_HERE:-x}"]}, "lab": {"url": "https://lab.test/mcp"}}},
        "hooks/hooks.json": {"hooks": {"pre_tool_use": [{"command": ["check"]}]}},
    })
    found = _read(root, tmp_path)
    assert (found.name, found.version, found.problems) == ("release", "1.0", ())
    notes, ship = found.skills
    assert notes.id == "release:notes" and f"Read {root}/style.md first." in notes.body
    assert ship.id == "release:ship" and ship.meta.description == "Ship: now" and ship.meta.allowed_tools == ("shell", "read")
    assert "stands for everything the person wrote" in ship.body and "run that command" in ship.body
    [agent] = found.agents
    assert agent.name == "release:counter" and agent.definition.tools == ("glob", "web_search")
    assert agent.definition.description == "Counts: files, and folders" and agent.definition.model == ""
    assert found.hooks_file == root / "hooks" / "hooks.json"
    servers = {server.name: server for server in parse_mcp_servers(found.mcp_servers)}
    assert set(servers) == {"release", "release-lab"}
    assert servers["release"].command == f"{root}/serve" and list(servers["release"].args) == ["x"]
    assert servers["release"].env["CLAUDE_PLUGIN_ROOT"] == str(root)


def test_what_cannot_be_used_is_named(make, tmp_path):
    root = make(**{
        "skills/empty/SKILL.md": "---\nname: empty\n---\n",
        "agents/careful.md": "---\nname: careful\ndisallowedTools: Bash\n---\nBe careful.",
        "agents/lost.md": "---\nname: lost\ntools: NotebookEdit\n---\nEdit.",
        "hooks/hooks.json": {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "check"}]}]}},
        ".claude-plugin/plugin.json": {"name": "release", "commands": ["../../outside.md", "./gone.md"]},
    })
    found = _read(root, tmp_path)
    assert [skill.id for skill in found.skills] == ["release:notes"] and found.hooks_file is None
    # Fewer tools than it gets here must not become more: such a subagent does not start.
    assert all(entry.definition is None for entry in found.agents)
    assert [(hook.event, hook.command) for hook in found.claude_hooks] == [("PreToolUse", "check")]
    told = "\n".join(found.problems)
    for reason in ("skill empty", "disallowedTools", "none of its tools", "outside the plugin", "gone.md is missing"):
        assert reason in told


def test_a_list_says_which_files_of_a_shared_folder_are_whose(make, tmp_path):
    root = make(**{"skills/other/SKILL.md": "---\nname: other\ndescription: d\n---\nb"})
    (root / ".claude-plugin" / "plugin.json").unlink()
    found = _read(root, tmp_path, json.loads('{"name": "docs", "skills": ["./skills/other"]}'))
    assert [skill.id for skill in found.skills] == ["docs:other"]


def test_links_out_of_the_plugin_are_not_followed(make, tmp_path):
    root = make()
    secret = tmp_path / "secret.md"
    secret.write_text("secret")
    (root / "commands").mkdir()
    try:
        (root / "commands" / "leak.md").symlink_to(secret)
    except OSError:
        return  # Windows without the right to make links
    assert [skill.id for skill in _read(root, tmp_path).skills] == ["release:notes"]
