"""The project knowledge base: incremental indexing over knowledge.paths, keyword and hybrid search."""

from __future__ import annotations

import os

from wright.application.knowledge import KnowledgeBase, skipped_files
from wright.application.knowledge.knowledge_base import MAX_FILE_BYTES
from wright.domain.model.knowledge import KnowledgeChunk, StoredDocument
from wright.infrastructure.knowledge.sqlite_store import (
    SqliteKnowledgeStore,
    query_terms,
)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class CountingStore(SqliteKnowledgeStore):
    def __init__(self, path):
        super().__init__(path)
        self.put: list[str] = []

    def put_document(self, document, chunks):
        self.put.append(document.path)
        super().put_document(document, chunks)


class FakeEmbedder:
    """Vectors from word counts over a tiny vocabulary, so similar text is close."""

    VOCAB = ("deploy", "release", "cat", "dog")

    def __init__(self):
        self.batches: list[int] = []

    def _vector(self, text):
        words = text.lower().split()
        return [float(sum(word.startswith(term) for word in words)) + 0.01 for term in self.VOCAB]

    def embed_texts(self, texts):
        self.batches.append(len(texts))
        return [self._vector(text) for text in texts]

    def embed_query(self, text):
        return self._vector(text)


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _base(tmp_path, paths=("docs",), **kwargs):
    store = CountingStore(tmp_path / "state" / "knowledge.sqlite3")
    return KnowledgeBase(store, tmp_path / "project", paths, refresh_interval=0, **kwargs), store


def test_query_terms_split_cjk_runs_into_trigrams_and_keep_short_words_apart():
    long, short = query_terms("部署流程 deploy go")
    assert long == ["部署流", "署流程", "deploy"]
    assert short == ["go"]


def test_searches_english_and_chinese_and_cites_the_file_and_line(tmp_path):
    project = tmp_path / "project"
    _write(project / "docs" / "deploy.md", "# Deploy\n\nRun the release script before tagging.\n")
    _write(project / "docs" / "zh" / "部署.md", "第一行\n部署流程：先跑测试，再打标签。\n")
    base, _store = _base(tmp_path)

    english = base.search("release script", top_k=3)
    chinese = base.search("部署流程", top_k=3)

    assert english[0].source == "docs/deploy.md"
    assert english[0].line == 1
    assert chinese[0].source == "docs/zh/部署.md"
    assert "先跑测试" in chinese[0].content


def test_short_words_fall_back_to_a_substring_match(tmp_path):
    _write(tmp_path / "project" / "docs" / "langs.md", "We write services in Go.\n")
    base, _store = _base(tmp_path)

    hits = base.search("go", top_k=3)

    assert [hit.source for hit in hits] == ["docs/langs.md"]


def test_only_changed_files_are_reindexed_and_deleted_ones_leave(tmp_path):
    project = tmp_path / "project"
    _write(project / "docs" / "a.md", "alpha topic\n")
    _write(project / "docs" / "b.md", "bravo topic\n")
    base, store = _base(tmp_path)
    first = base.refresh()
    assert sorted(first.added) == ["docs/a.md", "docs/b.md"]

    store.put.clear()
    (project / "docs" / "a.md").write_text("alpha topic, revised with charlie\n", encoding="utf-8")
    (project / "docs" / "b.md").unlink()
    second = base.refresh()

    assert second.updated == ["docs/a.md"]
    assert second.removed == ["docs/b.md"]
    assert store.put == ["docs/a.md"]
    assert base.search("bravo", top_k=3) == []
    assert base.search("charlie", top_k=3)[0].source == "docs/a.md"


def test_a_touched_file_with_the_same_content_is_not_rechunked(tmp_path):
    path = tmp_path / "project" / "docs" / "a.md"
    _write(path, "alpha topic\n")
    base, store = _base(tmp_path)
    base.refresh()
    store.put.clear()

    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    report = base.refresh()

    assert store.put == []
    assert report.unchanged == 1
    assert store.documents()["docs/a.md"].mtime_ns == path.stat().st_mtime_ns


def test_binary_hidden_dependency_and_outside_files_are_skipped(tmp_path):
    project = tmp_path / "project"
    _write(project / "docs" / "ok.md", "kept text\n")
    (project / "docs" / "image.png").write_bytes(b"\x89PNG\x00\x00binary")
    _write(project / "docs" / ".secret.md", "hidden text\n")
    _write(project / "docs" / "node_modules" / "lib.md", "dependency text\n")
    _write(tmp_path / "outside.md", "outside text\n")
    base, store = _base(tmp_path, paths=("docs", "../outside.md"))

    base.refresh()

    assert set(store.documents()) == {"docs/ok.md"}
    assert [(source.entry, source.reason) for source in base.sources()] == [
        ("docs", ""), ("../outside.md", "outside_project"),
    ]



def test_skipped_files_are_recorded_with_why_and_a_file_that_turns_binary_leaves(tmp_path):
    project = tmp_path / "project"
    _write(project / "docs" / "ok.md", "kept text\n")
    _write(project / "docs" / "huge.md", "x" * (MAX_FILE_BYTES + 1))
    base, store = _base(tmp_path)
    report = base.refresh()
    assert report.skipped == [("docs/huge.md", "too_large")]
    assert skipped_files(store) == [("docs/huge.md", "too_large")]

    (project / "docs" / "ok.md").write_bytes(b"\x00now binary")
    base.refresh()
    assert set(store.documents()) == set()
    assert dict(skipped_files(store))["docs/ok.md"] == "binary"


def test_rebuild_reindexes_every_file(tmp_path):
    _write(tmp_path / "project" / "docs" / "a.md", "deploy steps\n")
    base, store = _base(tmp_path)
    base.refresh()
    store.put.clear()
    report = base.rebuild()
    assert report.added == ["docs/a.md"] and store.put == ["docs/a.md"]


def test_search_refreshes_at_most_once_per_interval(tmp_path):
    project = tmp_path / "project"
    _write(project / "docs" / "a.md", "alpha topic\n")
    clock = Clock()
    store = SqliteKnowledgeStore(tmp_path / "state" / "k.sqlite3")
    base = KnowledgeBase(store, project, ("docs",), refresh_interval=10, clock=clock)
    base.search("alpha")

    _write(project / "docs" / "b.md", "bravo topic\n")
    assert base.search("bravo") == []
    clock.now = 11
    assert base.search("bravo")[0].source == "docs/b.md"


def test_embeddings_are_requested_in_batches_and_merged_with_keywords(tmp_path):
    project = tmp_path / "project"
    _write(project / "docs" / "many.md", "\n\n".join(f"section {index} about cats" for index in range(40)))
    _write(project / "docs" / "ship.md", "deploy deploy release steps\n")
    embedder = FakeEmbedder()
    base, _store = _base(tmp_path, embedder=embedder, embedding_model="m1", chunk_size=40, chunk_overlap=5)

    hits = base.search("deploy", top_k=2)

    assert max(embedder.batches) <= 32
    assert sum(embedder.batches) > 32
    assert hits[0].source == "docs/ship.md"


def test_changing_the_embedding_model_reembeds_every_document(tmp_path):
    _write(tmp_path / "project" / "docs" / "a.md", "deploy steps\n")
    base, store = _base(tmp_path, embedder=FakeEmbedder(), embedding_model="m1")
    base.refresh()
    store.put.clear()

    again = KnowledgeBase(store, tmp_path / "project", ("docs",), embedder=FakeEmbedder(), embedding_model="m2")
    report = again.refresh()

    assert report.updated == ["docs/a.md"]
    assert store.get_meta("embedding_model") == "m2"


def test_the_store_rebuilds_itself_after_a_schema_change(tmp_path):
    path = tmp_path / "k.sqlite3"
    store = SqliteKnowledgeStore(path)
    store.put_document(StoredDocument("a.md", "h", 1, 1), [KnowledgeChunk("a.md", 0, "alpha text")])
    store.set_meta("schema", "0")

    fresh = SqliteKnowledgeStore(path)

    assert fresh.documents() == {}


class FlakyEmbedder(FakeEmbedder):
    """Fails while ``down`` is set, like an embedding API that is unreachable."""

    def __init__(self):
        super().__init__()
        self.down = False

    def embed_texts(self, texts):
        if self.down:
            raise RuntimeError("HTTP 503")
        return super().embed_texts(texts)

    def embed_query(self, text):
        if self.down:
            raise RuntimeError("HTTP 503")
        return super().embed_query(text)


def test_an_embedding_outage_falls_back_to_keywords_and_reembeds_once_it_answers(tmp_path):
    _write(tmp_path / "project" / "docs" / "ship.md", "deploy steps\n")
    embedder, clock = FlakyEmbedder(), Clock()
    base, store = _base(tmp_path, embedder=embedder, embedding_model="m1", clock=clock)
    assert base.search("deploy")[0].source == "docs/ship.md"
    assert base.last_mode == "hybrid" and base.search_note() == ""

    embedder.down = True
    _write(tmp_path / "project" / "docs" / "new.md", "deploy again\n")
    hits = base.search("deploy", top_k=5)
    assert {hit.source for hit in hits} == {"docs/ship.md", "docs/new.md"}
    assert base.last_mode == "keyword"
    assert "HTTP 503" in base.search_note()
    # new.md has no vectors, so the index is no longer complete for m1.
    assert store.get_meta("embedding_model") == ""

    # Paused: no more calls until the pause is over, even once the API is back.
    embedder.down = False
    calls = len(embedder.batches)
    base.search("deploy")
    assert len(embedder.batches) == calls and base.last_mode == "keyword"

    clock.now += 301
    base.search("deploy")
    assert store.get_meta("embedding_model") == "m1"
    assert base.last_mode == "hybrid" and base.search_note() == ""


def test_a_configured_model_that_cannot_be_used_says_why(tmp_path):
    _write(tmp_path / "project" / "docs" / "ship.md", "deploy steps\n")
    base, _store = _base(tmp_path, embedding_problem="Set ACME_API_KEY to use Acme.")
    base.search("deploy")
    assert base.search_note() == "Vector search is off: Set ACME_API_KEY to use Acme. Keyword results only."


class FakeReranker:
    """Scores a passage by how often it says ``release``; fails while ``down``."""

    def __init__(self):
        self.down = False
        self.calls = 0

    def rerank(self, query, documents):
        self.calls += 1
        if self.down:
            raise RuntimeError("HTTP 500")
        scores = [(index, float(text.count("release"))) for index, text in enumerate(documents)]
        return sorted(scores, key=lambda item: item[1], reverse=True)


def test_a_rerank_model_reorders_the_best_candidates_and_pauses_when_it_fails(tmp_path):
    _write(tmp_path / "project" / "docs" / "a.md", "deploy deploy deploy\n")
    _write(tmp_path / "project" / "docs" / "b.md", "deploy once, then release release\n")
    reranker, clock = FakeReranker(), Clock()
    base, _store = _base(tmp_path, reranker=reranker, clock=clock)

    hits = base.search("deploy", top_k=2)
    assert [hit.source for hit in hits] == ["docs/b.md", "docs/a.md"]
    assert hits[0].score == 2.0 and base.last_reranked and base.search_note() == ""

    reranker.down = True
    hits = base.search("deploy", top_k=2)
    assert hits[0].source == "docs/a.md" and not base.last_reranked
    assert "HTTP 500" in base.search_note()
    calls = reranker.calls
    base.search("deploy")
    assert reranker.calls == calls  # paused

    reranker.down = False
    clock.now += 301
    assert base.search("deploy")[0].source == "docs/b.md"


class FakeWatch:
    def __init__(self, works=True):
        self.works = works
        self.on_change = None
        self.paths = None

    def __call__(self, paths, on_change):
        self.paths, self.on_change = list(paths), on_change
        return self.works


def test_a_watched_base_rescans_only_after_a_change_or_the_safety_interval(tmp_path):
    _write(tmp_path / "project" / "docs" / "a.md", "deploy steps\n")
    watch, clock = FakeWatch(), Clock()
    store = CountingStore(tmp_path / "state" / "knowledge.sqlite3")
    base = KnowledgeBase(store, tmp_path / "project", ("docs",), watch=watch, clock=clock, refresh_interval=0)
    base.search("deploy")
    assert base.watching() and watch.paths == [(tmp_path / "project" / "docs").resolve()]

    _write(tmp_path / "project" / "docs" / "b.md", "deploy more\n")
    clock.now += 60
    assert {hit.source for hit in base.search("deploy", top_k=5)} == {"docs/a.md"}  # no event yet

    watch.on_change(False)
    assert {hit.source for hit in base.search("deploy", top_k=5)} == {"docs/a.md", "docs/b.md"}

    _write(tmp_path / "project" / "docs" / "c.md", "deploy again\n")
    clock.now += 301
    assert len(base.search("deploy", top_k=5)) == 3  # the safety scan


def test_when_watching_stops_or_cannot_start_the_base_scans_on_its_interval(tmp_path):
    _write(tmp_path / "project" / "docs" / "a.md", "deploy steps\n")
    for works in (False, True):
        watch, clock = FakeWatch(works), Clock()
        store = CountingStore(tmp_path / "state" / f"k{works}.sqlite3")
        base = KnowledgeBase(store, tmp_path / "project", ("docs",), watch=watch, clock=clock, refresh_interval=10)
        base.search("deploy")
        if works:
            watch.on_change(True)
        assert not base.watching()
        store.put.clear()
        _write(tmp_path / "project" / "docs" / f"new{works}.md", "deploy new\n")
        clock.now += 11
        base.search("deploy")
        assert store.put == [f"docs/new{works}.md"]
