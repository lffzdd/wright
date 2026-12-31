"""Closing a session does what must happen before what may take long: interfaces wait a few seconds, then exit."""

import json

from wright.application.composition.runtime import (
    RuntimeConfig,
    assemble_runtime,
    shutdown_runtime,
)


def test_commands_end_and_the_session_is_saved_before_the_model_is_asked(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    workspace = tmp_path / "project"
    workspace.mkdir()
    runtime = assemble_runtime(RuntimeConfig(workspace=workspace, model="gpt-4o"), start_automation=False)
    session, memory = runtime.session_state, runtime.agent.memory
    saved = runtime.agent.checkpoint_store.path_for(session.session_id)
    seen = []

    def extract(_session, *, closing):
        seen.append((runtime.runtime_resources.commands.has_live(), json.loads(saved.read_text())["session"]["session_label"]))
        session.session_label = "extracted"
        raise RuntimeError("the model did not answer")

    monkeypatch.setattr(memory, "extraction_delay", lambda: 60.0)
    monkeypatch.setattr(memory, "flush_extraction", extract)
    started = runtime.runtime_resources.commands.execute(
        execution=_Shell(runtime), command="sleep 60", timeout=60, run_in_background=True, allow_background=True,
        emit_output=None, is_cancelled=lambda: False, root_turn_id="", run_id="",
        access_scope=None, set_cwd=lambda _path: None,
    )
    assert started.ok and runtime.runtime_resources.commands.has_live()
    session.session_label = "last words"

    shutdown_runtime(runtime)

    assert seen == [(False, "last words")]
    assert json.loads(saved.read_text())["session"]["session_label"] == "extracted"  # saved again, whatever it brought


class _Shell:
    """The person's own shell, which needs no grant."""

    grant = None

    def __init__(self, runtime):
        self._backend, self._session = runtime.agent.executor.backend, runtime.session_state

    def cwd(self):
        return self._backend.resolve_path(str(self._session.get_cwd()))

    def display_path(self, path):
        return self._backend.display_path(path)

    def start_shell(self, command, **_options):
        return self._backend.start_own_shell(command, cwd=self.cwd())
