from wright.application.composition.agent_factory import create_agent
from wright.domain.model.llm.events import ContentDone
from wright.domain.model.session import Session
from wright.domain.prompt import build_system_prompt, system_prompt_sections
from wright.infrastructure.storage.project_instructions import (
    MAX_PROJECT_INSTRUCTIONS_CHARS,
    read_project_instructions,
)


def _model(_messages, **_kwargs):
    yield ContentDone("ok", finish_reason="stop")


_model.context_limit = 128_000


def test_the_project_agents_md_goes_into_the_system_prompt(tmp_path):
    (tmp_path / "AGENTS.md").write_text("# Demo\n\nRun `make test` before finishing.\n", encoding="utf-8")
    session = Session.create("goal", tmp_path)
    create_agent(_model, [], session)
    prompt = session.message_records[0].message["content"]
    assert "# Project instructions" in prompt
    assert "Run `make test` before finishing." in prompt


def test_no_agents_md_means_no_section(tmp_path):
    session = Session.create("goal", tmp_path)
    create_agent(_model, [], session)
    assert "Project instructions" not in session.message_records[0].message["content"]


def test_the_project_section_keeps_its_own_headings_together():
    prompt = build_system_prompt([], memory_section="# Long-term memory\n\nUse it.",
                                 project_instructions="# Wright\n\nBe brief.\n\n## Tests\n\nRun them.")
    sections = dict(system_prompt_sections(prompt))
    assert "Long-term memory" in sections
    assert "Wright" not in sections and "Tests" not in sections
    assert "Run them." in sections["Project instructions"]


def test_a_long_agents_md_is_cut(tmp_path):
    (tmp_path / "AGENTS.md").write_text("x" * (MAX_PROJECT_INSTRUCTIONS_CHARS + 50), encoding="utf-8")
    text = read_project_instructions(tmp_path)
    assert text.endswith("[AGENTS.md was cut here]")
    assert len(text) < MAX_PROJECT_INSTRUCTIONS_CHARS + 50
    assert read_project_instructions(None) == ""
