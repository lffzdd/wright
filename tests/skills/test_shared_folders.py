"""Skills, commands and subagents a repository keeps in ``.claude`` and ``.agents``."""

from __future__ import annotations

import pytest

from wright.application.composition.settings import skill_switches
from wright.application.composition.stores import skill_store
from wright.application.workspace.skill_files import get_skill, list_skills
from wright.core.paths import agent_directories, project_skills_dir, user_skills_dir
from wright.domain.model.agent.definition import AgentDefinitionError
from wright.infrastructure.storage.agent_definitions import FileAgentDefinitions
from wright.infrastructure.storage.shared_folders import SharedFolders


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _skill(folder, name, body):
    _write(folder / name / "SKILL.md", f"---\nname: {name}\ndescription: About {name}\n---\n{body}\n")


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "project"
    path.mkdir()
    return path


def test_skills_and_commands_keep_their_plain_names(root):
    _skill(root / ".claude" / "skills", "release", "Write notes.")
    _skill(root / ".agents" / "skills", "lint", "Run the linter.")
    _write(root / ".claude" / "commands" / "deploy.md", "Deploy $ARGUMENTS.")
    skills = skill_switches(root)

    assert {"release", "lint", "deploy"} <= {meta.id for meta in skills.list_metas()}
    assert skills.get("release").body == "Write notes."
    assert skills.get("deploy").body.endswith("Deploy $ARGUMENTS.")
    # A new file counts from the next look on.
    _skill(root / ".claude" / "skills", "late", "Later.")
    assert skills.get("late").body == "Later."


def test_wrights_own_folder_comes_first_and_the_users_last(root):
    for folder, body in ((project_skills_dir(root), "wright"), (root / ".claude" / "skills", "claude"),
                         (root / ".agents" / "skills", "agents"), (user_skills_dir(), "user")):
        _skill(folder, "both", body)
    _skill(root / ".agents" / "skills", "shared", "agents")
    _skill(user_skills_dir(), "shared", "user")
    skills = skill_switches(root)
    assert skills.get("both").body == "wright" and skills.get("shared").body == "agents"

    rows = {(row["scope"], row["id"]): row for row in list_skills(root, skill_store(), skills)["skills"]}
    assert ("shared", "both") not in rows
    assert not rows["shared", "shared"]["shadowed"] and rows["user", "shared"]["shadowed"]
    assert "agents" in get_skill(root, skill_store(), skills, "shared", "shared")["text"]


def test_a_folder_linked_within_the_project_is_followed_but_not_out_of_it(root, tmp_path):
    _skill(root / ".agents" / "skills", "one", "Shared.")
    (root / ".claude").mkdir()
    (root / ".claude" / "skills").symlink_to(root / ".agents" / "skills", target_is_directory=True)
    _write(tmp_path / "elsewhere" / "x.md", "Outside.")
    (root / ".claude" / "commands").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    shared = SharedFolders(root)
    assert [skill.id for skill in shared.skills()] == ["one"]
    assert any("commands" in problem for problem in shared.problems())


def test_subagents_written_for_claude_code(root):
    _write(root / ".claude" / "agents" / "checker.md",
           "---\nname: checker\ndescription: Checks: everything\ntools: Read, Grep, Bash\nmodel: sonnet\ncolor: red\n---\nCheck it.")
    _write(root / ".claude" / "agents" / "strict.md", "---\ndescription: x\ndisallowedTools: Bash\n---\nCheck it.")
    _write(root / ".wright" / "agents" / "own.md", "---\nname: own\ndescription: Own\n---\nOwn.")
    definitions = FileAgentDefinitions(agent_directories(root), shared=SharedFolders(root))

    assert [entry.name for entry in definitions.entries()] == ["checker", "own", "strict"]
    found = definitions.get("checker")
    assert found.tools == ("read", "grep", "shell") and found.model == ""
    # Taking a tool away is not something to skip over.
    with pytest.raises(AgentDefinitionError, match="disallowedTools"):
        definitions.get("strict")
