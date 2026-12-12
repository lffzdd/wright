import subprocess
import sys
import threading

from jsonschema import validators

from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.composition.knowledge import (
    knowledge_status,
    optional_knowledge_tools,
)
from wright.application.execution.roles import tools_for_role
from wright.application.models import EnvironmentCredentials
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.domain.model.knowledge import MAX_HIT_CONTENT_CHARS, KnowledgeHit
from wright.domain.model.llm.catalog import ModelRouter
from wright.domain.model.llm.providers import ProviderRegistry, ProviderSpec
from wright.domain.model.settings import KnowledgeSettings
from wright.domain.model.tool import ToolCall
from wright.infrastructure.knowledge import watch_paths
from wright.infrastructure.storage.skill_registry import SkillRegistry
from wright.infrastructure.storage.skills import write_skill
from wright.infrastructure.tools.knowledge import build_knowledge_tools
from wright.infrastructure.tools.skill_tools import build_skill_tools


class FakeProvider:
    def __init__(self, hits=None, error=None):
        self.hits = hits or []
        self.error = error
        self.queries = []

    def search(self, query, top_k):
        self.queries.append((query, top_k))
        if self.error is not None:
            raise self.error
        return list(self.hits)


def test_top_k_out_of_range_rejected_by_schema(tmp_path):
    tool = build_knowledge_tools(FakeProvider())[0]
    outcome = ToolDispatchService(
        {tool.name: tool},
        assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path),
    ).execute([
        ToolCall("knowledge_search", {"query": "q", "top_k": 11}, "c1")
    ])[0]
    assert outcome.status == "failed"
    assert outcome.result.data["error"]["type"] == "tool_input_validation"
    assert any(
        issue["validator"] in {"maximum", "minimum"}
        for issue in outcome.result.data["error"]["issues"]
    )


def test_schema_is_valid_json_schema():
    tool = build_knowledge_tools(FakeProvider())[0]
    validator_cls = validators.validator_for(tool.parameters)
    validator_cls.check_schema(tool.parameters)


def test_keyword_search_reads_only_the_local_index():
    tool = build_knowledge_tools(FakeProvider())[0]
    result = tool.describe_access({"query": "q"})
    assert result.operations == frozenset({"internal_read"})


def test_search_through_an_embedding_api_declares_network_access():
    tool = build_knowledge_tools(FakeProvider(), uses_network=True)[0]
    result = tool.describe_access({"query": "q"})
    assert result.operations == frozenset({"network_read"})
    assert "network_read" in result.risk_flags


def test_tool_wraps_untrusted_content_and_truncates():
    provider = FakeProvider([
        KnowledgeHit(content="密" * (MAX_HIT_CONTENT_CHARS + 50), score=0.9, source="doc.md"),
    ])
    result = build_knowledge_tools(provider)[0].call({"query": "q", "top_k": 1}, None)
    assert result.ok
    assert result.data["warning"]
    assert result.data["truncated"] is True
    content = result.data["hits"][0]["content"]
    assert "<untrusted-knowledge source=\"doc.md\">" in content
    assert "not verified fact" in result.data["warning"]


def test_knowledge_tools_absent_when_disabled(tmp_path):
    assert optional_knowledge_tools(KnowledgeSettings(), tmp_path) == []
    assert optional_knowledge_tools(KnowledgeSettings(enabled=False), tmp_path) == []


def test_knowledge_tools_present_when_enabled(tmp_path):
    names = [tool.name for tool in optional_knowledge_tools(KnowledgeSettings(enabled=True), tmp_path)]
    assert names == ["knowledge_search"]


def test_child_keeps_knowledge_search_but_drops_skill_tools(tmp_path):
    write_skill(
        tmp_path,
        "release-check",
        name="release-check",
        description="发布时使用",
        body="先跑测试",
    )
    tools = tools_for_role([
        *build_knowledge_tools(FakeProvider()),
        *build_skill_tools(SkillRegistry(tmp_path)),
    ], "child")
    names = {tool.name for tool in tools}
    assert "knowledge_search" in names
    assert "skill" not in names
    assert "list_skills" not in names
    assert "load_skill" not in names
    assert "unload_skill" not in names


def test_keyword_search_runs_without_asking(tmp_path):
    tool = build_knowledge_tools(FakeProvider([KnowledgeHit(content="x", score=1.0, source="docs/a.md")]))[0]
    outcome = ToolDispatchService(
        {tool.name: tool},
        assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path),
    ).execute([ToolCall("knowledge_search", {"query": "q"}, "c1")])[0]
    assert outcome.status == "succeeded"


def _router(keys):
    acme = ProviderSpec("acme", "Acme", "https://api.acme.example/v1", "ACME_API_KEY")
    return ModelRouter(ProviderRegistry([acme]), EnvironmentCredentials(keys, []))


def test_an_embedding_model_makes_search_hybrid_and_ask_first(tmp_path):
    settings = KnowledgeSettings(enabled=True, embedding_model="acme/embed-1")
    [tool] = optional_knowledge_tools(settings, tmp_path, router=_router({"ACME_API_KEY": "k"}))
    access = tool.access_descriptor({"query": "deploy"})
    assert "network_read" in access.operations
    assert knowledge_status(settings, tmp_path, router=_router({"ACME_API_KEY": "k"}))["search"] == "hybrid"


def test_an_unusable_embedding_model_keeps_search_local_and_says_why(tmp_path):
    settings = KnowledgeSettings(enabled=True, embedding_model="acme/embed-1")
    [tool] = optional_knowledge_tools(settings, tmp_path, router=_router({}))
    assert tool.access_descriptor({"query": "deploy"}).operations == frozenset({"internal_read"})
    status = knowledge_status(settings, tmp_path, router=_router({}))
    assert status["search"] == "keyword"
    assert "ACME_API_KEY" in status["embedding"]["problem"]


def test_a_rerank_model_alone_also_makes_search_ask_first(tmp_path):
    settings = KnowledgeSettings(enabled=True, rerank_model="acme/rerank-1")
    [tool] = optional_knowledge_tools(settings, tmp_path, router=_router({"ACME_API_KEY": "k"}))
    assert "network_read" in tool.access_descriptor({"query": "deploy"}).operations
    status = knowledge_status(settings, tmp_path, router=_router({"ACME_API_KEY": "k"}))
    assert status["search"] == "keyword" and status["rerank"]["active"] is True


def test_real_watcher_reports_changes_and_exits_cleanly(tmp_path):
    # Interpreter shutdown with a live native watcher must not abort the worker.
    script = """
import sys
from pathlib import Path
from tests.knowledge.test_tools import _watch_new_file

_watch_new_file(Path(sys.argv[1]))
"""
    subprocess.run([sys.executable, "-c", script, str(tmp_path)], check=True, timeout=30)


def _watch_new_file(tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    seen = threading.Event()

    class Base:
        def on_change(self, stopped):
            if not stopped:
                seen.set()

    base = Base()
    assert watch_paths([folder], base.on_change) is True
    assert watch_paths([tmp_path / "missing"], base.on_change) is False
    deadline = 0
    while not seen.is_set() and deadline < 40:
        (folder / f"note{deadline}.md").write_text("hello", encoding="utf-8")
        seen.wait(0.5)
        deadline += 1
    assert seen.is_set()
