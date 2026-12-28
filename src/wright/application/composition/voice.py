"""Spoken input: the chosen model, and the words of the project it should know."""

from __future__ import annotations

from pathlib import Path

from ...common.errors import coded
from ...domain.gateway.credentials import CredentialError
from ...domain.model.voice import respell, vocabulary
from ...infrastructure.llm.speech_api import SpeechError, SpeechModel, write_down
from ...infrastructure.runtime.microphone import open_microphone
from ..models.directory import ModelDirectory
from ..workspace.git_status import changed_files, current_branch
from .settings import model_directory, settings_service


def chosen_speech_model(project_root: Path | None, directory: ModelDirectory | None = None) -> SpeechModel:
    """The model of ``voice.model`` with its endpoint and key. Raises SpeechError when it cannot be used."""
    ref = settings_service(project_root).load().voice.model.strip()
    provider_id, _, model = ref.partition("/")
    if not provider_id or not model:
        raise coded(
            SpeechError("No speech model is chosen. Choose one in Settings > Models > Speech model"), "error.voice_model_missing",
        )
    directory = directory or model_directory()
    try:
        key = directory.api_key(provider_id)
        provider = directory.registry().get(provider_id)
    except CredentialError as exc:
        raise coded(SpeechError(f"The speech model cannot be used: {exc}"), "error.voice_model_unready", reason=exc) from exc
    return SpeechModel(ref, provider.id, provider.name, model, str(provider.base_url), key)


def spoken_text(project_root: Path | None, audio: bytes, *, workspace: Path | None = None) -> str:
    """What was said in a WAV recording, with names spelled as in the code. ``workspace`` is where the work happens."""
    model = chosen_speech_model(project_root)
    place = workspace or project_root
    words = vocabulary(
        project_root.name if project_root else "", (current_branch(place) or "") if place else "",
        changed_files(place) if place else (),
    )
    return respell(write_down(model, audio, words), words)


__all__ = ["chosen_speech_model", "open_microphone", "spoken_text"]
