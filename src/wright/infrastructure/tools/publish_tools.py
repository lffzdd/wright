"""Push the current branch and open a pull request, each after its own approval."""

from __future__ import annotations

from ...domain.model.publication import PublicationError, PublicationRequest
from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_runtime import ToolRuntime


def _publish(args: dict, runtime: ToolRuntime) -> ToolResult:
    # What is sent comes from the approved grant, never from the arguments.
    del args
    if runtime.publication is None:
        return ToolResult.fail("This call has no approved push or pull request")
    try:
        return ToolResult.success(runtime.publication.publish(runtime.is_cancelled))
    except PublicationError as exc:
        return ToolResult.fail(str(exc))


def _access(subject: str) -> ToolAccess:
    return ToolAccess(
        frozenset({"publish", "network_write"}), subject=subject,
        risk_flags=("network_write", "mutates_remote_state"), reason="publish to a remote repository",
    )


git_push_tool = Tool(
    name="git_push",
    description=(
        "Push the checked-out branch to a remote with the user's own Git sign-in. "
        "Works in sandboxed sessions, where `git push` in the shell cannot sign in. "
        "Wright runs it outside the sandbox after the user approves the exact address, branch and commits; "
        "every push asks. It pushes the current commit to the branch of the same name: no force, tags or other branches. "
        "Commit first; uncommitted changes are not pushed."
    ),
    parameters={
        "type": "object",
        "properties": {
            "remote": {"type": "string", "description": "Name of a configured remote", "default": "origin"},
        },
        "additionalProperties": False,
    },
    call=_publish,
    access_descriptor=lambda args: _access(f"git push {args.get('remote', 'origin')}"),
    publication_request=lambda args: PublicationRequest("push", str(args.get("remote") or "origin")),
    required_capabilities=frozenset({"publish"}),
    execution_timeout=1800,
    defer_to_model=True,
)

create_pull_request_tool = Tool(
    name="create_pull_request",
    description=(
        "Open a GitHub pull request for the checked-out branch with the user's own gh sign-in. "
        "Works in sandboxed sessions, where `gh` in the shell is signed out. Push the branch with git_push first. "
        "Wright sends it outside the sandbox after the user approves the repository, base, title and body; "
        "every request asks. Returns the link."
    ),
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "minLength": 1, "description": "One line"},
            "body": {"type": "string", "description": "Text in Markdown"},
            "base": {"type": "string", "minLength": 1, "description": "Branch to merge into, such as main"},
            "draft": {"type": "boolean", "default": False},
            "remote": {"type": "string", "description": "Remote that has the pushed branch", "default": "origin"},
            "base_remote": {
                "type": "string",
                "description": "Remote of the repository that receives the pull request, such as upstream when remote is a fork; default: remote",
            },
        },
        "required": ["title", "body", "base"],
        "additionalProperties": False,
    },
    call=_publish,
    access_descriptor=lambda args: _access(f"gh pr create --base {args.get('base', '')}"),
    publication_request=lambda args: PublicationRequest(
        "pull_request", str(args.get("remote") or "origin"), args["title"], args["body"], args["base"],
        str(args.get("base_remote") or ""), bool(args.get("draft")),
    ),
    required_capabilities=frozenset({"publish"}),
    execution_timeout=600,
    defer_to_model=True,
)

publish_tools = [git_push_tool, create_pull_request_tool]

__all__ = ["create_pull_request_tool", "git_push_tool", "publish_tools"]
