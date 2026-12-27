"""Recall by meaning: what is sent, what it adds to the word match, and what happens when it fails."""

import sqlite3
import threading

import pytest

from tests.memory.helpers import episode, make_service
from wright.application.composition import memory_assembly
from wright.application.memory.dto import WriteRequest
from wright.application.memory.recall import prepare_turn_context
from wright.application.memory.vectors import BATCH, MemoryVectors, embedded_texts, fuse
from wright.domain.gateway.memory import SelectorChoice
from wright.domain.model.memory import Lesson

TOPICS = {"deploy": ("上线", "deploy", "release"), "colour": ("颜色", "colour"), "lunch": ("午饭", "lunch")}


class Embedder:
    """One direction per topic, so that texts of one topic are near in any language."""

    def __init__(self):
        self.sent = []
        self.fail = False

    def embed_texts(self, texts):
        self.sent.append(list(texts))
        if self.fail:
            raise RuntimeError("down")
        return [[1.0 if any(word in text for word in words) else 0.01 for words in TOPICS.values()] for text in texts]

    def embed_query(self, text):
        return self.embed_texts([text])[0]


class Selector:
    def select(self, **kwargs):
        self.seen = kwargs
        return SelectorChoice()


@pytest.fixture
def memory(tmp_path):
    service = make_service(tmp_path)
    service.selector = Selector()
    embedder = Embedder()
    now = [0.0]
    service.vectors = MemoryVectors(service.store, embedder, "acme/embed", clock=lambda: now[0])
    space = "repo:proj-a"

    def write(text, **kwargs):
        return service.write_fact(WriteRequest(content=text, kind="fact", space_id=space, actor="user", **kwargs)).fact

    service.write = write
    service.embedder, service.now, service.space = embedder, now, space
    return service


def recall(service, question):
    prepare_turn_context(service, question, space_ids=[service.space, "global"], project_id="proj-a", include_recent=False)
    return service.selector.seen["fact_manifest"], service.selector.seen["episode_manifest"]


def filler(service, count=80):
    for number in range(count):
        service.write(f"第 {number} 号仓库的午饭安排 {number}")


def test_a_fact_in_another_language_reaches_the_selector(memory):
    wanted = memory.write("上线前要两个人批准")
    memory.clock.advance(days=1)
    filler(memory, 75)
    vectors, memory.vectors = memory.vectors, None
    assert wanted.id not in recall(memory, "who signs off a deploy")[0]
    memory.vectors = vectors
    recall(memory, "who signs off a deploy")  # Many are new: they are worked off meanwhile.
    for thread in threading.enumerate():
        if thread.name == "wright-memory-vectors":
            thread.join(5)
    facts, _ = recall(memory, "who signs off a deploy")
    assert wanted.id in facts.splitlines()[0]
    assert memory.embedder.sent[-1] == ["who signs off a deploy"]


def test_an_episode_is_found_by_meaning(memory):
    for number in range(3):
        memory.save_episode(episode(f"ep-{number}", goal=["改颜色", "午饭统计", "上线脚本"][number], outcome="好了"))
    _, episodes = recall(memory, "fix the release")
    assert episodes.startswith("- ep-2 ")


def test_new_memories_go_along_with_the_question_and_only_once(memory):
    memory.write("上线前要两个人批准")
    recall(memory, "deploy")
    recall(memory, "deploy")
    assert memory.embedder.sent == [["deploy", "上线前要两个人批准"], ["deploy"]]


def test_a_sensitive_fact_or_question_is_never_sent(memory):
    memory.write("上线前要两个人批准")
    memory.write_fact(WriteRequest(content="用户对花生过敏", kind="fact", subject="user", space_id="global", actor="user"))
    assert [item for item in memory.list_facts() if item.sensitivity == "sensitive"]
    recall(memory, "deploy")
    assert "过敏" not in str(memory.embedder.sent)
    memory.embedder.sent.clear()
    recall(memory, "我确诊了糖尿病，午饭吃什么")
    assert memory.embedder.sent == []


def test_a_failure_leaves_the_word_match_and_pauses(memory):
    wanted = memory.write("上线前要两个人批准")
    memory.embedder.fail = True
    assert wanted.id in recall(memory, "上线要谁批准")[0]
    recall(memory, "上线要谁批准")
    assert len(memory.embedder.sent) == 1
    memory.embedder.fail, memory.now[0] = False, 301.0
    recall(memory, "上线要谁批准")
    assert len(memory.embedder.sent) == 2


def rows(service):
    with sqlite3.connect(service.store.path) as connection:
        return {row[0] for row in connection.execute("SELECT item_id FROM vectors")}


def test_a_vector_goes_with_its_text(memory):
    fact = memory.write("上线前要两个人批准")
    memory.save_episode(episode("ep-1", goal="上线脚本"))
    recall(memory, "deploy")
    assert rows(memory) == {fact.id, "ep-1"}
    memory.forget(fact.id, actor="user")
    memory.discard_episodes(["ep-1"], session_id="s")
    memory.discard_episodes(["ep-1"], session_id=episode("ep-1").session_id)
    assert rows(memory) == set()
    # Computed before the forget, saved after it.
    memory.store.save_vectors("acme/embed", {fact.id: ("d", [1.0])})
    assert rows(memory) == set()


def test_a_changed_text_or_model_is_embedded_again(memory):
    fact = memory.write("上线前要两个人批准")
    recall(memory, "deploy")
    memory.update_fact(fact.id, actor="user", content="上线前要三个人批准")
    recall(memory, "deploy")
    assert memory.embedder.sent[-1] == ["deploy", "上线前要三个人批准"]
    memory.vectors.model = "acme/other"
    recall(memory, "deploy")
    assert len(memory.embedder.sent[-1]) == 2


def test_search_marks_what_was_found_only_by_meaning(memory):
    memory.write("上线前要两个人批准")
    memory.write("deploy 脚本在 ops 目录")
    hits = memory.search("deploy", space_ids=[memory.space])
    assert [(hit.match, "deploy" in hit.summary) for hit in hits] == [("words", True), ("meaning", False)]
    assert "match" not in hits[0].to_dict() and hits[1].to_dict()["match"] == "meaning"


def test_ranks_agreeing_beat_one_high_rank():
    assert fuse(["a", "b", "c"], ["d", "b"])[0] == "b"
    assert BATCH > 1


def test_off_without_a_model_and_when_it_cannot_be_used(tmp_path, caplog):
    assert memory_assembly.assemble_memory_manager(object(), directory=tmp_path / "a").service.vectors is None
    manager = memory_assembly.assemble_memory_manager(
        object(), directory=tmp_path / "b", embedding_model="nobody/embed"
    )
    assert manager.service.vectors is None and "keyword-only" in caplog.text


@pytest.mark.parametrize("sensitive", [{"goal": "我确诊了糖尿病，安排上线"}, {"goal": "上线脚本", "outcome": "用户确诊了糖尿病"}])
def test_an_episode_with_sensitive_text_is_never_sent(memory, sensitive):
    memory.save_episode(episode("ep-1", **sensitive))
    memory.save_episode(episode("ep-2", goal="发布说明", outcome="好了"))
    recall(memory, "deploy")
    assert "糖尿病" not in str(memory.embedder.sent) and "发布说明" in str(memory.embedder.sent)
    assert rows(memory) == {"ep-2"}


def test_a_vector_goes_when_a_lesson_is_taken_out_of_the_text(memory):
    memory.save_episode(episode("ep-1", goal="午饭统计"))
    memory.save_episode(episode("ep-2", goal="上线脚本"))
    memory.add_lessons("ep-2", [Lesson("上线", "先跑测试", "上线前", "success", sources=("ep-1",))])
    before = embedded_texts((), [memory.get_episode("ep-2")])
    recall(memory, "deploy")
    assert rows(memory) == {"ep-1", "ep-2"}
    memory.discard_episodes(["ep-1"], session_id=episode("ep-1").session_id)
    assert not memory.get_episode("ep-2").lessons and rows(memory) == set()
    # Asked for with the old text before it was taken out, answered after.
    memory.vectors.closest("deploy", before)
    assert "先跑测试" in str(memory.embedder.sent[-1]) and rows(memory) == set()
