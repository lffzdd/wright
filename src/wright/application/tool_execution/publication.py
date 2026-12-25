"""Describe a resolved push or pull request to the permission layer."""

from __future__ import annotations

from copy import deepcopy

from ...domain.model.publication import Publication
from ...domain.model.tool import AccessTarget, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.policy.permission.types import PermissionSubject


def publication_subject(tool: Tool, arguments: dict, publication: Publication) -> PermissionSubject:
    """The access is what will really be sent, not what the arguments say."""
    access = tool.describe_access(arguments)
    shown = f"ssh://{publication.host}:{publication.port}" if "://" not in publication.url else publication.url
    resolved = type(access)(
        access.operations, (AccessTarget("remote", shown, "publish"),), publication.subject, access.risk_flags, access.reason,
    )
    planned = deepcopy(arguments)

    def validate(final: dict) -> ToolResult | None:
        if final == planned:
            return None
        return ToolResult.fail("A push or pull request cannot be changed while it is being approved")

    details = {"publication": publication.to_display(), "preview": publication_text(publication)}
    return PermissionSubject(
        tool.name, tool.requires_user_interaction, lambda _args: resolved, validate, lambda _args, _cwd: details,
        publication=publication,
    )


def publication_text(publication: Publication) -> str:
    """The whole request as plain text, for interfaces without their own layout."""
    request = publication.request
    lines = [f"Remote: {request.remote} -> {publication.url}"]
    if publication.configured_url:
        lines.append(f"Configured address: {publication.configured_url}")
    lines.append(f"Branch: {publication.branch}{' (new on the remote)' if publication.new_branch else ''}")
    lines.append(f"Commit: {publication.commit}")
    lines.append(f"Commits: {publication.commit_count}")
    lines += [f"  {item.sha[:10]} {item.subject}" for item in publication.commits]
    if hidden := publication.commit_count - len(publication.commits):
        lines.append(f"  and {hidden} older ones")
    if request.kind == "pull_request":
        lines += [f"Pull request: {publication.head} -> {publication.repository}:{request.base}",
                  f"Draft: {'yes' if request.draft else 'no'}", f"Title: {request.title}", "Body:", request.body]
    return "\n".join(lines)


__all__ = ["publication_subject", "publication_text"]
