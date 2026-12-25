"""扫描、解析和原子写入 skills/<id>/SKILL.md。"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from ...domain.model.skills import (
    MAX_SKILL_BODY_CHARS,
    MAX_SKILL_COMPATIBILITY_CHARS,
    MAX_SKILL_DESCRIPTION_CHARS,
    MAX_SKILL_FILE_BYTES,
    MAX_SKILL_ID_CHARS,
    MAX_SKILL_LICENSE_CHARS,
    MAX_SKILL_NAME_CHARS,
    MAX_SKILLS,
    SAFE_SKILL_ID_RE,
    SkillDefinition,
    SkillMeta,
    SkillNotFoundError,
    SkillStoreError,
)
from ...domain.model.tool_names import canonical_tool_name
from .frontmatter import FrontmatterError, parse_frontmatter

# Frontmatter keys with behavior or a reserved metadata slot.
# Suggestions come only from allowed-tools. They never grant permission.
_RESERVED_KEYS = frozenset({
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
})


def normalize_skill_id(skill_id: str) -> str:
    value = str(skill_id).strip()
    value = value.removesuffix("/SKILL.md")
    if "/" in value or "\\" in value or value in {".", ".."}:
        raise SkillStoreError("skill_id must be a safe directory name without path components")
    if not value or SAFE_SKILL_ID_RE.fullmatch(value) is None:
        raise SkillStoreError(
            f"skill_id must match {SAFE_SKILL_ID_RE.pattern} and contain no path components"
        )
    if len(value) > MAX_SKILL_ID_CHARS:
        raise SkillStoreError(f"skill_id must not exceed {MAX_SKILL_ID_CHARS} characters")
    return value


def skill_file_path(directory: Path, skill_id: str) -> Path:
    directory = directory.expanduser().resolve()
    normalized = normalize_skill_id(skill_id)
    path = (directory / normalized / "SKILL.md").resolve()
    if path.parent.parent != directory or path.parent.name != normalized:
        raise SkillStoreError("skill path escapes the skills directory")
    return path


def _required_text(value: object, field: str, max_chars: int) -> str:
    if not isinstance(value, str):
        raise SkillStoreError(f"{field} must be a string")
    cleaned = " ".join(value.splitlines()).strip()
    if not cleaned:
        raise SkillStoreError(f"skill frontmatter is missing {field}")
    if len(cleaned) > max_chars:
        raise SkillStoreError(
            f"{field} must not exceed {max_chars} characters (got {len(cleaned)})"
        )
    return cleaned


def _optional_text(value: object, field: str, max_chars: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise SkillStoreError(f"{field} must be a string")
    cleaned = " ".join(value.splitlines()).strip()
    if len(cleaned) > max_chars:
        raise SkillStoreError(
            f"{field} must not exceed {max_chars} characters (got {len(cleaned)})"
        )
    return cleaned


def _plain_metadata(value: Any, *, depth: int = 0) -> Any:
    """Keep JSON-like metadata. safe_load already blocks arbitrary objects."""
    if depth > 6:
        raise SkillStoreError("metadata is nested too deeply")
    if value is None or isinstance(value, (str, int, bool)):
        if isinstance(value, str) and len(value) > 4_000:
            raise SkillStoreError("metadata string is too long")
        return value
    if isinstance(value, float):
        if value != value or value in {float("inf"), float("-inf")}:
            raise SkillStoreError("metadata must not contain NaN or infinity")
        return value
    if isinstance(value, list):
        if len(value) > 50:
            raise SkillStoreError("metadata list is too long")
        return [_plain_metadata(item, depth=depth + 1) for item in value]
    if isinstance(value, dict):
        if len(value) > 50:
            raise SkillStoreError("metadata has too many fields")
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key.strip():
                raise SkillStoreError("metadata keys must be non-empty strings")
            cleaned[key] = _plain_metadata(item, depth=depth + 1)
        return cleaned
    raise SkillStoreError(f"metadata contains an unsupported type: {type(value).__name__}")


def _metadata_pairs(value: object) -> tuple[tuple[str, str], ...]:
    if value is None:
        return ()
    if not isinstance(value, dict):
        raise SkillStoreError("metadata must be a mapping")
    plain = _plain_metadata(value)
    return tuple(
        (key, json.dumps(item, ensure_ascii=False, sort_keys=True))
        for key, item in plain.items()
    )


def _extra_pairs(frontmatter: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    pairs: list[tuple[str, str]] = []
    for key, value in frontmatter.items():
        if key in _RESERVED_KEYS:
            continue
        if not isinstance(key, str) or not key.strip():
            raise SkillStoreError("frontmatter keys must be non-empty strings")
        plain = _plain_metadata(value)
        pairs.append((key, json.dumps(plain, ensure_ascii=False, sort_keys=True)))
    return tuple(pairs)


def parse_skill_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    try:
        return parse_frontmatter(text)
    except FrontmatterError as exc:
        raise SkillStoreError(f"SKILL.md: {exc}") from exc


def _allowed_tools(value: object, *, field: str) -> tuple[str, ...]:
    """Normalize the spec string or a YAML sequence to one suggestion tuple."""
    if value is None:
        return ()
    if isinstance(value, str):
        # Spec form is a space-delimited string. A YAML sequence is the same field.
        parts = list(value.split())
    elif isinstance(value, list):
        parts = list(value)
    else:
        raise SkillStoreError(f"{field} must be a string or a list of strings")
    tools: list[str] = []
    for item in parts:
        if not isinstance(item, str) or not item.strip():
            raise SkillStoreError(f"every item in {field} must be a non-empty string")
        name = item.strip()
        if len(name) > 200 or any(char.isspace() or ord(char) < 32 for char in name):
            raise SkillStoreError(f"{field} contains an invalid tool name: {name!r}")
        name = canonical_tool_name(name)
        if name not in tools:
            tools.append(name)
    return tuple(tools)


def _normalize_allowed_tools(frontmatter: dict[str, Any]) -> tuple[str, ...]:
    if "allowed_tools" in frontmatter:
        raise SkillStoreError("use allowed-tools; allowed_tools is no longer accepted")
    if "allowed-tools" not in frontmatter:
        return ()
    return _allowed_tools(frontmatter.get("allowed-tools"), field="allowed-tools")


def parse_skill_markdown(skill_id: str, text: str, path: Path) -> SkillDefinition:
    frontmatter, body = parse_skill_frontmatter(text)
    name = _required_text(frontmatter.get("name"), "name", MAX_SKILL_NAME_CHARS)
    if name != skill_id:
        raise SkillStoreError(f"name must match the directory name: {skill_id}")
    description = _required_text(
        frontmatter.get("description"), "description", MAX_SKILL_DESCRIPTION_CHARS
    )
    cleaned_body = body.strip()
    if len(cleaned_body) > MAX_SKILL_BODY_CHARS:
        raise SkillStoreError(
            f"skill body must not exceed {MAX_SKILL_BODY_CHARS} characters"
            f" (got {len(cleaned_body)})"
        )
    return SkillDefinition(
        meta=SkillMeta(
            id=skill_id,
            name=name,
            description=description,
            allowed_tools=_normalize_allowed_tools(frontmatter),
            path=path,
            license=_optional_text(
                frontmatter.get("license"), "license", MAX_SKILL_LICENSE_CHARS
            ),
            compatibility=_optional_text(
                frontmatter.get("compatibility"),
                "compatibility",
                MAX_SKILL_COMPATIBILITY_CHARS,
            ),
            metadata=_metadata_pairs(frontmatter.get("metadata")),
            extra=_extra_pairs(frontmatter),
        ),
        body=cleaned_body,
    )


def _reject_symlink(path: Path, label: str) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise SkillStoreError(f"refusing symlink: {label}")


def read_skill_file(path: Path) -> str:
    path = path.resolve()
    _reject_symlink(path, str(path))
    if not path.is_file():
        raise SkillNotFoundError(f"skill not found: {path}")
    size = path.stat().st_size
    if size > MAX_SKILL_FILE_BYTES:
        raise SkillStoreError(
            f"skill file is too large ({size} bytes, limit {MAX_SKILL_FILE_BYTES})"
        )
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise SkillStoreError(
            f"SKILL.md is not valid UTF-8 ({path.name}): {exc.reason}"
        ) from exc
    except OSError as exc:
        raise SkillStoreError(f"cannot read {path.name}: {exc}") from exc


def load_skill_file(path: Path, skill_id: str | None = None) -> SkillDefinition:
    path = path.resolve()
    text = read_skill_file(path)
    resolved_id = skill_id or path.parent.name
    return parse_skill_markdown(normalize_skill_id(resolved_id), text, path)


def _yaml_scalar(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def dump_skill_markdown(
    name: str,
    description: str,
    body: str,
    allowed_tools: list[str] | None = None,
) -> str:
    """Write allowed-tools. name is the skill directory name."""
    lines = [
        "---",
        f"name: {_yaml_scalar(name)}",
        f"description: {_yaml_scalar(description)}",
    ]
    if allowed_tools:
        rendered = ", ".join(_yaml_scalar(item) for item in allowed_tools)
        lines.append(f"allowed-tools: [{rendered}]")
    lines.append("---")
    lines.append("")
    lines.append(body.rstrip())
    lines.append("")
    return "\n".join(lines)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def write_skill(
    directory: Path,
    skill_id: str,
    *,
    name: str,
    description: str,
    body: str,
    allowed_tools: list[str] | None = None,
) -> Path:
    """测试和人工维护用的写入入口；不暴露给模型。"""
    return write_skill_text(directory, skill_id, dump_skill_markdown(name, description, body, allowed_tools))


def write_skill_text(directory: Path, skill_id: str, text: str) -> Path:
    """Write the whole SKILL.md, once it has proved to load."""
    path = skill_file_path(directory, skill_id)
    if len(text.encode("utf-8")) > MAX_SKILL_FILE_BYTES:
        raise SkillStoreError("skill file exceeds the size limit")
    parse_skill_markdown(normalize_skill_id(skill_id), text, path)
    _atomic_write(path, text)
    return path


def broken_skills(directory: Path) -> dict[str, str]:
    """The skills in the directory whose file does not load, with the reason."""
    broken: dict[str, str] = {}
    directory = directory.expanduser().resolve()
    try:
        children = sorted(directory.iterdir(), key=lambda path: path.name) if directory.is_dir() else []
    except OSError:
        return broken
    for child in children:
        if SAFE_SKILL_ID_RE.fullmatch(child.name) is None or child.is_symlink() or not (child / "SKILL.md").is_file():
            continue
        try:
            load_skill_file(child / "SKILL.md", child.name)
        except SkillStoreError as exc:
            broken[child.name] = str(exc)
    return broken


def scan_skills(directory: Path) -> tuple[list[SkillDefinition], list[str]]:
    """扫描目录。单个坏 skill 只记录错误，不让整个仓库不可用。"""
    directory = directory.expanduser().resolve()
    if not directory.is_dir():
        return [], []

    definitions: list[SkillDefinition] = []
    errors: list[str] = []
    try:
        children = sorted(directory.iterdir(), key=lambda path: path.name)
    except OSError as exc:
        return [], [f"cannot scan skill directory {directory}: {exc}"]
    for child in children:
        try:
            if child.is_symlink():
                errors.append(f"skipped symlinked directory: {child.name}")
                continue
            if not child.is_dir():
                continue
        except OSError as exc:
            errors.append(f"skipped unreadable directory {child.name}: {exc}")
            continue
        try:
            skill_id = normalize_skill_id(child.name)
        except SkillStoreError as exc:
            errors.append(f"skipped invalid skill id {child.name!r}: {exc}")
            continue
        skill_path = child / "SKILL.md"
        try:
            if skill_path.is_symlink():
                errors.append(f"skipped symlink: {skill_id}")
                continue
            if not skill_path.is_file():
                errors.append(f"skipped directory without SKILL.md: {skill_id}")
                continue
        except OSError as exc:
            errors.append(f"skipped unreadable skill {skill_id}: {exc}")
            continue
        if len(definitions) >= MAX_SKILLS:
            errors.append(
                f"reached the skill limit of {MAX_SKILLS}; ignored {skill_id}"
            )
            continue
        try:
            definitions.append(load_skill_file(skill_path, skill_id))
        except SkillStoreError as exc:
            errors.append(f"skipped invalid skill {skill_id}: {exc}")
    return definitions, errors


__all__ = [
    "broken_skills",
    "dump_skill_markdown",
    "load_skill_file",
    "normalize_skill_id",
    "parse_skill_frontmatter",
    "parse_skill_markdown",
    "read_skill_file",
    "scan_skills",
    "skill_file_path",
    "write_skill",
    "write_skill_text",
]


class FileSkillStore:
    """The file functions above behind the ``ISkillStore`` port."""

    normalize_id = staticmethod(normalize_skill_id)
    file_path = staticmethod(skill_file_path)
    load = staticmethod(load_skill_file)
    scan = staticmethod(scan_skills)
    broken = staticmethod(broken_skills)
    read = staticmethod(read_skill_file)
    write_text = staticmethod(write_skill_text)
    write = staticmethod(write_skill)
