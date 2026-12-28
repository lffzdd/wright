"""HTTP adapter for spoken input: a recording goes in, and what was said comes back for the composer."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from ...application.composition.voice import chosen_speech_model, spoken_text
from ...domain.model.settings import SettingsError
from .errors import error_detail
from .runtime_manager import RuntimeManager, RuntimeManagerError

# One byte more than is taken, so that what is too long is noticed without being read whole.
_MOST = 10 * 1024 * 1024 + 1


def add_voice_routes(router: APIRouter, manager: RuntimeManager, auth: Any) -> None:
    def places(session_id: str, project_id: str) -> tuple[Path, Path]:
        if not session_id:
            root = manager.project_root_for(project_id) if project_id else manager.project_root
            return root, root
        try:
            workspace, directory = manager.read_root(session_id, registered_id=project_id or None)
        except RuntimeManagerError:  # not begun yet: its message is being written
            return places("", project_id)
        return Path(directory.project_root), workspace

    @router.get("/voice")
    def read_speech_model(project_id: str = "", _: None = auth) -> dict[str, str]:
        """Who the next recording would be sent to; asked before one is made."""
        root = manager.project_root_for(project_id) if project_id else manager.project_root
        try:
            model = chosen_speech_model(root)
        except (RuntimeError, SettingsError) as exc:
            raise HTTPException(status_code=409, detail=error_detail(exc)) from exc
        return {"provider": model.provider_name, "model": model.model}

    @router.post("/voice")
    async def write_down_recording(
        file: Annotated[UploadFile, File()], session_id: Annotated[str, Form()] = "",
        project_id: Annotated[str, Form()] = "", _: None = auth,
    ) -> dict[str, str]:
        """The recording is not kept: it goes to the chosen provider and nowhere else."""
        audio = await file.read(_MOST)

        def run() -> str:
            root, workspace = places(session_id, project_id)
            return spoken_text(root, audio, workspace=workspace)

        try:
            return {"text": await asyncio.to_thread(run)}
        except (RuntimeError, SettingsError) as exc:
            raise HTTPException(status_code=getattr(exc, "status_code", None) or 409, detail=error_detail(exc)) from exc


__all__ = ["add_voice_routes"]
