"""generate_image: make or change a picture with the image model chosen in the settings."""

from __future__ import annotations

import math
from collections.abc import Callable
from contextlib import AbstractContextManager
from io import BytesIO
from pathlib import Path, PurePath
from typing import Any

from ...domain.model.llm.image_models import IMAGE_ASPECTS
from ...domain.model.tool import CHOSEN_PROVIDER, AccessTarget, ToolAccess, ToolResult
from ...domain.model.tool_definition import ALL_ROLES, Tool
from ...domain.model.tool_names import GENERATE_IMAGE
from ...domain.model.tool_runtime import ToolCancelledError, ToolRuntime
from ..llm.image_api import (
    REQUEST_TIMEOUT,
    ImageError,
    ImageModel,
    download_image,
    image_reply,
    image_request,
    resized_request,
)
from ..llm.image_cli import CliImageModel, generate_cli
from ..storage.attachments import (
    MAX_ATTACHMENT_BYTES,
    AttachmentError,
    checked_image,
    image_as,
    inspect_image,
)
from .file.common import (
    _backend,
    _path_lock,
    _relative_file,
    _safe_path,
    _shown_path,
    _write_bytes,
)

MAX_IMAGES = 5
# What a file name may end with, and the format that is then written.
_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}

# The chosen model; ImageError says why there is none. Read for each call, so a choice made meanwhile counts.
Backend = ImageModel | CliImageModel
Choose = Callable[[], Backend]
# Records the request in the usage ledger; the block sets ``reply`` on what it yields.
Account = Callable[[Backend, str], AbstractContextManager[dict[str, Any]]]

_DESCRIPTION = """Generate an image from a description, or change existing images. Use it when the user wants a picture, \
or the project needs one: an illustration, icon, texture, photo-like placeholder. Do not use it for charts, diagrams or \
simple shapes that code or SVG draws exactly.
- A model may not have every shape; the error then lists its sizes. Crop to the shape that is needed, never stretch.
- To change or combine images, name their files in `images`, or use `last_images` for images in this conversation that \
have no file. Leave both out for a new image.
- `file` saves the image in the project. Without it, the image is kept in the session's temporary folder and the result \
says where, so it can be copied or changed later.
- The user sees the image in the conversation. You see it too: check that it is what was asked for.
- One call makes one image and uses plan allowance or incurs API charges. Do not make variants nobody asked for."""


def _chosen(choose: Choose) -> Backend | None:
    try:
        return choose()
    except ImageError:
        return None


def _names(value: Any) -> list[str]:
    return [str(item) for item in value if str(item).strip()] if isinstance(value, list) else []


def _input_images(args: dict[str, Any], runtime: ToolRuntime) -> list[tuple[bytes, str]]:
    backend = _backend(runtime)
    found: list[bytes] = []
    for name in _names(args.get("images")):
        path = _safe_path(name, runtime)
        if backend.metadata(path).kind != "file":
            raise ImageError(f"There is no image file {_shown_path(path, runtime)}")
        found.append(backend.read_bytes(path, MAX_ATTACHMENT_BYTES + 1))
    last = int(args.get("last_images") or 0)
    if last:
        artifacts = runtime.capabilities.artifacts if runtime.capabilities is not None else None
        recent = artifacts.recent(last) if artifacts is not None and artifacts.recent is not None else []
        if len(recent) < last:
            raise ImageError(f"This conversation has only {len(recent)} images; name the files in `images`, or ask the user to attach them")
        found.extend(recent)
    if len(found) > MAX_IMAGES:
        raise ImageError(f"At most {MAX_IMAGES} images can be changed at once")
    images = []
    for data in found:
        data = checked_image(data)
        images.append((data, inspect_image(BytesIO(data))[0]))
    return images


def _generate(args: dict[str, Any], runtime: ToolRuntime, choose: Choose, account: Account) -> ToolResult:
    model = choose()
    grant = getattr(runtime.execution, "grant", None)
    if isinstance(model, ImageModel) and "external_unknown" in getattr(grant, "operations", ()):
        raise ImageError("Image backend changed after authorization. Request approval again.")
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        return ToolResult.fail("prompt must not be empty")
    wanted = str(args.get("file") or "").strip()
    suffix = PurePath(wanted).suffix.lower()
    if wanted and suffix not in _FORMATS:
        return ToolResult.fail("file must end in .png, .jpg or .webp")
    aspect = str(args.get("aspect") or "")
    images = _input_images(args, runtime)
    transparent = args.get("transparent_background") is True
    if transparent and suffix in {".jpg", ".jpeg"}:
        raise ImageError("Use PNG or WebP for a transparent background")
    if transparent and not isinstance(model, CliImageModel):
        raise ImageError("The transparent background option requires a CLI image backend")
    if isinstance(model, ImageModel) and images and not aspect and model.dialect == "siliconflow":
        # The other providers keep the shape of what they change; here a square would come back.
        aspect = _shape(images[0][0])
    runtime.raise_if_cancelled()
    with account(model, runtime.capabilities.scope.session_id) as entry:
        if isinstance(model, CliImageModel):
            reply = generate_cli(model, prompt, images, aspect, transparent, runtime)
        else:
            request = image_request(model, prompt, images, aspect)
            response = _send(model, bool(images), request, runtime)
            if resized := resized_request(request, response, aspect, model):
                response = _send(model, bool(images), resized, runtime)
            reply = image_reply(model, response)
        entry["reply"] = reply
    runtime.raise_if_cancelled()
    data = checked_image(reply.data or download_image(reply.link, model, MAX_ATTACHMENT_BYTES))
    if wanted:
        data = image_as(data, _FORMATS[suffix])
    media_type, own_suffix, width, height = inspect_image(BytesIO(data))
    # Everything is kept before the project is touched: a picture that was paid for is not lost to a file that cannot be written.
    kept = _keep(data, own_suffix, runtime)
    ref = runtime.capabilities.artifacts.register(
        data, name=PurePath(wanted).name if wanted else kept.name if kept else f"image{own_suffix}", media_type=media_type,
        run_id=runtime.capabilities.scope.run_id, call_id=runtime.tool_call_id,
    )
    result: dict[str, Any] = {"file": str(kept) if kept else "", "width": width, "height": height, "model": model.ref}
    if wanted:
        try:
            path = _safe_path(wanted, runtime)
            with _path_lock(path):
                _backend(runtime).ensure_directory(path.parent)
                _write_bytes(path, data, runtime)
            result["file"] = _relative_file(path, runtime)
            if kept:
                kept.unlink(missing_ok=True)
        except (OSError, ValueError) as exc:
            result["problem"] = f"The image could not be saved as {wanted}: {exc}. It is in `file` instead."
    return ToolResult.success(result, summary=f"image {width}x{height}", artifacts=(ref,))


def _shape(data: bytes) -> str:
    _, _, width, height = inspect_image(BytesIO(data))

    def distance(aspect: str) -> float:
        wide, high = map(int, aspect.split(":"))
        return abs(math.log(width / height * high / wide))

    return min(IMAGE_ASPECTS, key=distance)


def _send(model: ImageModel, editing: bool, request: dict[str, Any], runtime: ToolRuntime) -> Any:
    return runtime.network.request(
        "POST", model.url(editing), operation="network_write", headers=model.headers(), timeout=REQUEST_TIMEOUT, **request,
    )


def _keep(data: bytes, suffix: str, runtime: ToolRuntime) -> Path | None:
    folder = _backend(runtime).grant.temporary
    if not folder:
        return None
    for number in range(1, 10_000):
        path = Path(folder) / f"image-{number}{suffix}"
        try:
            with path.open("xb") as target:
                target.write(data)
            return path
        except FileExistsError:
            continue
        except OSError:
            return None
    return None


def build_image_tool(choose: Choose, account: Account) -> Tool:
    def describe(args: dict[str, Any]) -> ToolAccess:
        model = _chosen(choose)
        if model is None:
            # The call only says what is missing.
            return ToolAccess(frozenset({"internal_read"}), subject=str(args.get("prompt") or ""), reason="no image model is chosen")
        inputs = _names(args.get("images"))
        saved = str(args.get("file") or "").strip()
        editing = bool(inputs or args.get("last_images"))
        prompt = str(args.get("prompt") or "").strip()
        if isinstance(model, CliImageModel):
            targets = [AccessTarget("provider", model.model, "external_unknown"),
                       AccessTarget("provider", model.model, "network_write")]
            subject = model.subject(prompt)
            flags = ()
        else:
            targets = [AccessTarget("provider", model.url(editing), "network_write", kind="url", http_method="POST")]
            subject = prompt
            flags = (CHOSEN_PROVIDER,)
        targets += [AccessTarget("images", name, "file_read", False, "file") for name in inputs]
        if saved:
            targets += [AccessTarget("file", saved, operation, False, "file") for operation in ("file_read", "file_write")]
        return ToolAccess(
            frozenset(target.operation for target in targets), tuple(targets), subject=subject,
            risk_flags=flags, reason="sends the description and images to the image model the user chose",
        )

    def call(args: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
        try:
            return _generate(args, runtime, choose, account)
        except ToolCancelledError:
            raise
        except (ImageError, AttachmentError, OSError, RuntimeError, ValueError) as exc:
            return ToolResult.fail(str(exc), code=getattr(exc, "display_code", ""), params=getattr(exc, "display_params", None))

    return Tool(
        name=GENERATE_IMAGE,
        roles=ALL_ROLES,
        description=_DESCRIPTION,
        parameters={
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "What the image shows and in what style; for a change, what to change and what to leave as it is",
                },
                "images": {
                    "type": "array", "items": {"type": "string"}, "maxItems": MAX_IMAGES,
                    "description": "Image files to change or combine",
                },
                "last_images": {
                    "type": "integer", "minimum": 1, "maximum": MAX_IMAGES,
                    "description": "How many of the newest images in this conversation to change or combine",
                },
                "transparent_background": {"type": "boolean", "description": "Request real transparency (CLI only). Use PNG or WebP."},
                "aspect": {"type": "string", "enum": list(IMAGE_ASPECTS), "description": "Width to height; the provider decides when left out"},
                "file": {"type": "string", "description": "Where to save it in the project; ends in .png, .jpg or .webp"},
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
        call=call,
        access_descriptor=describe,
        required_capabilities=frozenset({"network", "execution", "artifacts"}),
        defer_to_model=True,
        # Without a model it is only found by a search, so it costs no other request anything.
        stub_to_model=_chosen(choose) is not None,
        execution_timeout=REQUEST_TIMEOUT * 2 + 60,
        is_concurrency_safe=lambda args: not args.get("file"),
    )


__all__ = ["MAX_IMAGES", "build_image_tool"]
