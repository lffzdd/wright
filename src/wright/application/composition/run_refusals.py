"""What a scheduled run was not allowed to do, and letting its schedule do it from now on.

Nobody is there to ask while it runs. A person who reads the run afterwards can allow each thing for the project,
as on an approval card: only what is listed here, in the narrowest form there is a rule for.
"""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

from ...domain.model.session.errors import CheckpointError
from ...domain.model.tool import ToolCall, ToolResult
from ...domain.policy.permission.hosts import format_authority
from ...domain.policy.permission.settings import PermissionRule
from ..permission.defaults import PermissionDefaults
from ..workspace.schedule_api import ScheduleApiError, run_schedule
from .settings import permission_defaults
from .stores import open_autonomy_store, project_checkpoints, run_conversations

# The proxy lists these hosts too, but no permission would have helped.
_UNREACHABLE = ("could not resolve", "connection failed", "proxy closed")


def was_refused(result: ToolResult | None) -> bool:
    """By a permission, or by the sandbox while the command ran."""
    data = getattr(result, "data", None)
    if not isinstance(data, dict):
        return False
    if data.get("sandbox_denial") or _refused_hosts(data):
        return True
    permission = data.get("permission")
    return isinstance(permission, dict) and permission.get("decision") != "allow"


def refusals_of_run(project_root: Path, run_id: str) -> dict[str, Any]:
    """``schedule`` is None once it is deleted. Raises ScheduleApiError when there is no such run."""
    schedule = run_schedule(open_autonomy_store, project_root, run_id)
    defaults = permission_defaults(project_root)
    items = [{**_shown(item), "allowed": _is_allowed(defaults, item)} for item in _found(project_root, run_id, defaults)]
    return {"schedule": schedule, "items": items}


def allow_refused(project_root: Path, run_id: str, item_id: str) -> dict[str, Any]:
    """Allow one of the things listed for the run, for this project. Raises PermissionDefaultsError when it cannot be saved."""
    defaults = permission_defaults(project_root)
    item = next((item for item in _found(project_root, run_id, defaults) if item["id"] == item_id and _offer(item)), None)
    if item is None:
        raise ScheduleApiError("this run was not refused such a thing")
    if not _is_allowed(defaults, item):
        if item.get("rule"):
            defaults.add_offered(item["rule"], "project")
        else:
            defaults.add_allow(item["resource"], "project")
    return refusals_of_run(project_root, run_id)


def _found(project_root: Path, run_id: str, defaults: PermissionDefaults) -> list[dict[str, Any]]:
    store = project_checkpoints(project_root)
    if not store.exists(run_id):
        store = run_conversations(project_root)
        if not store.exists(run_id):
            return []
    try:
        records = list(store.load(run_id).tool_executions.values())
    except CheckpointError:
        return []
    items: dict[str, dict[str, Any]] = {}
    for record in records:
        # What came after the run, in the conversation it became, was asked about there.
        if record.run_id == records[0].run_id and was_refused(record.result):
            for item in _items(record.call, record.result, defaults):
                items.setdefault(item["id"], item)
    return list(items.values())


def _items(call: ToolCall, result: ToolResult, defaults: PermissionDefaults) -> list[dict[str, Any]]:
    data = result.data
    found = [_host(item, defaults) for item in _refused_hosts(data)]
    if denial := data.get("sandbox_denial"):
        found.append(_path(denial))
    if data.get("permission"):
        found.append(_call(call, result))
    return found


def _host(denied: dict[str, Any], defaults: PermissionDefaults) -> dict[str, Any]:
    host, port = str(denied.get("host") or ""), int(denied.get("port") or 0)
    target = format_authority(host, port)
    if denied.get("reason") != "not allowed":
        return _item("site", target, why="unsafe")
    if not defaults.opens_host(host, port, with_rule=True):
        return _item("site", target, why="rule")
    return _item("site", target, resource={"kind": "network", "host": target}, address=(host, port))


def _path(denial: dict[str, Any]) -> dict[str, Any]:
    path = str(denial.get("path") or "")
    if denial.get("credential"):
        return _item("read", path, why="credential")
    if folder := denial.get("grant_write_directory"):
        return _item("write", folder, resource={"kind": "directory", "path": folder, "operations": ["file_read", "file_write"]})
    if folder := denial.get("grant_directory"):
        return _item("read", folder, resource={"kind": "directory", "path": folder, "operations": ["file_read"]})
    return _item("path", path, why="unsafe")


def _call(call: ToolCall, result: ToolResult) -> dict[str, Any]:
    record = (result.permission_audit or {}).get("project_rule")
    if isinstance(record, dict):
        try:
            rule = PermissionRule.from_persistent(record)
        except (TypeError, ValueError):
            rule = None
        if rule is not None:
            return _item(*_named(rule), rule=record)
    arguments = call.arguments if isinstance(call.arguments, dict) else {}
    target = next((str(arguments[key]) for key in ("command", "file", "path", "url") if arguments.get(key)), call.name)
    asked = result.data["permission"].get("source") == "no_interaction"
    return _item("command" if "command" in arguments else "call", target, why="each_time" if asked else "rule")


def _named(rule: PermissionRule) -> tuple[str, str]:
    if rule.kind == "command":
        program = Path(rule.argv[0]).name
        return ("program", program) if len(rule.argv) == 1 else ("commands", " ".join((program, *rule.argv[1:])))
    if rule.kind == "file":
        return "write" if "file_write" in rule.operations else "read", str(Path(rule.root) / rule.pattern)
    if rule.kind == "network":
        return "site", f"{', '.join(rule.methods)} {rule.scheme}://{format_authority(rule.host, rule.port)}"
    if rule.kind == "publication":
        return "publish", rule.pattern
    return "tool", rule.host if rule.kind == "website" else rule.tool_name


def _item(kind: str, target: str, *, why: str = "", **how: Any) -> dict[str, Any]:
    return {"id": sha256(f"{kind}\n{target}".encode()).hexdigest()[:16], "kind": kind, "target": target, "why": why, **how}


def _offer(item: dict[str, Any]) -> bool:
    return not item["why"]


def _shown(item: dict[str, Any]) -> dict[str, Any]:
    return {key: item[key] for key in ("id", "kind", "target", "why")}


def _is_allowed(defaults: PermissionDefaults, item: dict[str, Any]) -> bool:
    if not _offer(item):
        return False
    if "address" in item:
        return defaults.opens_host(*item["address"])
    if item.get("rule"):
        return defaults.has_offered(item["rule"], "project")
    return defaults.has_allow(item["resource"], "project")


def _refused_hosts(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in data.get("network_denials") or () if not str(item.get("reason", "")).startswith(_UNREACHABLE)]


__all__ = ["allow_refused", "refusals_of_run", "was_refused"]
