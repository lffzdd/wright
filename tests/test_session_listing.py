"""The recent-session list shows real checkpoints with recognizable titles."""

import json
import subprocess
from datetime import datetime

from wright.domain.model.session import Session
from wright.infrastructure.persistence.session.repository import FileSessionRepository


def test_listing_skips_bookkeeping_and_titles_by_request(tmp_path):
    store = FileSessionRepository(tmp_path / "sessions")
    session = Session.create("(interactive session)", tmp_path)
    session.begin_user_turn("fix the login bug")
    session.append_user_message("fix the login bug")
    session.mark_failed(error="Model request failed (HTTP 400): bad")
    store.save(session)
    (tmp_path / "sessions" / "open_requests.json").write_text(json.dumps({"abc": "def"}))

    rows = store.list_recent_sessions(limit=10)

    assert [row["session_id"] for row in rows] == [session.session_id]
    assert rows[0]["user_goal"] == "fix the login bug"
    assert rows[0]["status"] == "failed"
    assert store.latest_session_id() == session.session_id


def test_title_stays_on_first_request_after_follow_ups(tmp_path):
    store = FileSessionRepository(tmp_path / "sessions")
    session = Session.create("(interactive session)", tmp_path)
    for prompt in ("list web/src", "ok", "?"):
        session.begin_user_turn(prompt)
        session.append_user_message(prompt)
        session.mark_completed()

    assert session.display_title() == "list web/src"
    # The current-turn goal keeps following the latest request.
    assert session.current_goal() == "?"
    store.save(session)
    assert store.list_recent_sessions(limit=10)[0]["user_goal"] == "list web/src"


def test_label_overrides_first_request(tmp_path):
    session = Session.create("(interactive session)", tmp_path)
    session.begin_user_turn("list web/src")
    session.session_label = "Web audit"
    assert session.display_title() == "Web audit"


def test_listing_keeps_the_branch_the_session_was_saved_on(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "-C", str(project), "init", "-q", "-b", "fix/token-refresh"], check=True)
    store = FileSessionRepository(tmp_path / "sessions")
    session = Session.create("(interactive session)", project)
    session.begin_user_turn("fix the race")
    session.append_user_message("fix the race")
    store.save(session)

    # Switching branches later does not rewrite what the list shows.
    subprocess.run(["git", "-C", str(project), "checkout", "-q", "-b", "main"], check=True)
    row = store.list_recent_sessions(limit=10)[0]
    assert row["git_branch"] == "fix/token-refresh"
    assert row["branch_name"] is None


def test_older_checkpoints_get_their_branch_from_git_history(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "-C", str(project), "init", "-q", "-b", "main"], check=True)
    store = FileSessionRepository(tmp_path / "sessions")
    session = Session.create("(interactive session)", project)
    session.begin_user_turn("old work")
    session.append_user_message("old work")
    path = store.save(session)
    # A checkpoint from before branches were recorded, saved while on feat/old.
    data = json.loads(path.read_text())
    del data["session"]["git_branch"]
    path.write_text(json.dumps(data))
    saved = datetime.fromisoformat(data["saved_at"]).timestamp()
    zero = "0" * 40
    (project / ".git" / "logs").mkdir(exist_ok=True)
    (project / ".git" / "logs" / "HEAD").write_text(
        f"{zero} {zero} T <t@t> {int(saved) - 60} +0000\tcheckout: moving from main to feat/old\n"
        f"{zero} {zero} T <t@t> {int(saved) + 60} +0000\tcheckout: moving from feat/old to main\n"
    )
    assert store.list_recent_sessions(limit=10)[0]["git_branch"] == "feat/old"


def test_title_leaves_out_the_text_of_attached_files(tmp_path):
    store = FileSessionRepository(tmp_path / "sessions")
    capture = f"[file src/主程序.py sha256={'a' * 64} captured]\nprint('hi')"
    for prompt, title in (
        (f"read @[src/主程序.py] and run it\n\n{capture}", "read src/主程序.py and run it"),
        (capture, "src/主程序.py"),
        ("[attached file notes a.md size=4]\nbody", "notes a.md"),
    ):
        session = Session.create("(interactive session)", tmp_path)
        session.begin_user_turn(prompt)
        session.append_user_message(prompt)
        store.save(session)

        assert session.display_title() == title
        rows = {row["session_id"]: row for row in store.list_recent_sessions(limit=10)}
        assert rows[session.session_id]["user_goal"] == title
