"""Scheduled runs that a work does."""

from __future__ import annotations

import pytest

from tests.autonomy.test_agent_integration import _final, _runtime
from tests.permission_helpers import memory_permissions
from tests.responses import event
from wright.application.composition.job_runner import launch_job_run
from wright.application.composition.works import WorkSettings
from wright.application.workspace.schedule_api import create_schedule, project_action
from wright.domain.model.scheduling import TriggerSpec
from wright.domain.policy import PermissionSettings
from wright.infrastructure.persistence.autonomy_store import AutonomyStore
from wright.infrastructure.tools import tools
from wright.infrastructure.tools.knowledge import build_knowledge_tools


class _Seen:
    model = "script"
    context_limit = 128_000
    request: tuple = ()

    def __call__(self, messages, **kwargs):
        type(self).request = (self.model, str(messages[0]), {tool["name"]: tool for tool in kwargs["tools"]})
        yield event(_final("done"))


class _Documents:
    """Knowledge that remembers what it was kept to."""

    kept: tuple = ()

    def search(self, query, top_k):
        return []

    def only(self, sources):
        type(self).kept = tuple(sources)
        return self


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    workspace, store, session, scheduler, events, background, services = _runtime(tmp_path)

    def start(work):
        store.create_job(
            name="weekly", prompt="write it", trigger=TriggerSpec(type="once", run_at=0), now=0, run_config={"work": work},
        )
        run_id = store.materialize_due(now=0)[0]
        store.claim_next_run(now=0)
        launch = launch_job_run(
            run_id=run_id, execution=store, root_session=session, scheduler=scheduler, llm=_Seen(),
            base_tools=[], every_tool=[*tools, *build_knowledge_tools(_Documents())], permission_service=memory_permissions(PermissionSettings(), workspace),
            background_runtime=background, services=services,
        )
        if launch is not None:
            events.get(timeout=5)
        return launch, store.get_run(run_id)

    yield start
    background.shutdown(session.control_plane)
    store.close()


def test_a_run_is_done_by_its_work(run):
    works = WorkSettings("en")
    helper = works.save(None, {"name": "Reader", "description": "Looks things up", "blocks": ["web"]})
    report = works.save(None, {
        "name": "Report", "instructions": "Five lines at most.", "blocks": ["instructions", "files"], "works": [helper["id"]], "model": "slow",
    })
    launch, finished = run(report["id"])
    assert finished.status == "completed", finished.error
    model, prompt, offered = _Seen.request
    assert model == "slow" and "Five lines at most." in prompt
    assert "glob" in offered and "web_fetch" not in offered
    assert "- Reader: Looks things up" in offered["spawn_agent"]["description"]
    assert launch.session.work["id"] == report["id"]


def test_a_run_is_told_the_instructions_of_the_project_only_with_the_block(run, tmp_path):
    works = WorkSettings("en")
    for blocks, told in (["project"], True), ([], False):
        for folder in tmp_path.iterdir():
            if folder.is_dir() and folder.name != "home":
                (folder / "AGENTS.md").write_text("Use tabs.", encoding="utf-8")
        (tmp_path / "AGENTS.md").write_text("Use tabs.", encoding="utf-8")
        run(works.save(None, {"name": "Weekly", "instructions": "Report.", "blocks": blocks})["id"])
        assert ("Use tabs." in _Seen.request[1]) is told
        # Its own are a block too, which it goes without here.
        assert "Report." not in _Seen.request[1]


def test_a_run_looks_in_the_documents_of_its_work(run):
    asking = WorkSettings("en").save(None, {"name": "Asks", "blocks": ["knowledge"], "knowledge": ["project:setting:docs"]})
    _, finished = run(asking["id"])
    assert finished.status == "completed", finished.error
    assert "knowledge_search" in str(_Seen.request) and _Documents.kept == ("project:setting:docs",)


def test_a_run_whose_work_is_gone_fails_instead_of_being_done_by_another(run):
    _Seen.request = ()
    launch, finished = run("gone")
    assert launch is None and finished.status == "failed" and "work unavailable" in finished.error
    assert not _Seen.request


def test_a_schedule_is_handed_to_another_work_and_back(tmp_path):
    def store(root, session_id):
        return AutonomyStore(tmp_path / "tasks.sqlite3", session_id=session_id, workspace_dir=root)

    trigger = {"type": "interval", "every_seconds": 3600}
    made = create_schedule(store, tmp_path, name="n", prompt="p", trigger=trigger, work="review")
    assert made["run_config"] == {"work": "review"}
    assert project_action(store, tmp_path, made["id"], "update", name="m")["run_config"] == {"work": "review"}
    assert project_action(store, tmp_path, made["id"], "update", work="writing")["run_config"] == {"work": "writing"}
    assert project_action(store, tmp_path, made["id"], "update", work="")["run_config"] == {}
