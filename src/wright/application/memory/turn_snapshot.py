"""Capture one user turn's episode facts without reading a later turn.

Recall blocks, hook text, and runtime events are not user input.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ...domain.model.memory import (
    EVIDENCE_ID_RE,
    MAX_EPISODE_AGENTS,
    MAX_EPISODE_EVIDENCE,
    MAX_EPISODE_GOAL_CHARS,
    MAX_EPISODE_OUTCOME_CHARS,
    MAX_EPISODE_TOOLS,
    MAX_EVIDENCE_TEXT,
)
from ...domain.model.memory.space import SpaceError, personal_space_id
from ...domain.model.session import USER_AUTHORED_SOURCES
from ...domain.policy.memory import (
    bounded_masked_text,
    mask_secrets,
    tool_failure_text,
    tool_target,
)
from ...domain.policy.memory.personal_scope import TopicRequest, topic_request
from ...domain.policy.memory.user_text import requests_memory_pause

MEMORY_LOOKUPS = frozenset({"memory_read", "memory_search", "memory_space"})
FACT_OPERATIONS = frozenset({"memory_write", "memory_update", "memory_forget"})

_RECALL_OR_HOOK_PREFIXES = (
    "<system-reminder",
    "<hook-additional-context",
)
_LIVE_AGENT_STATUSES = frozenset({"pending", "running"})


def real_user_texts(session_state: Any) -> list[str]:
    """User-authored text for the active turn only."""
    start = int(getattr(session_state, "active_turn_start_message_index", 0))
    records = getattr(session_state, "message_records", [])
    texts: list[str] = []
    for record in records[start:]:
        if getattr(record, "source", "") not in USER_AUTHORED_SOURCES:
            continue
        message = getattr(record, "message", {})
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            continue
        stripped = content.lstrip()
        if stripped.startswith(_RECALL_OR_HOOK_PREFIXES):
            continue
        texts.append(content)
    return texts


def turn_pauses_memory(session_state: Any) -> bool:
    """An interjection can pause the rest of a turn, but cannot silently re-enable it."""
    return any(requests_memory_pause(text) for text in real_user_texts(session_state))


def turn_topic_request(session_state: Any) -> TopicRequest | None:
    texts = real_user_texts(session_state)
    return topic_request(texts[-1]) if texts else None


_COMMIT_LINE = re.compile(r"^\[[^\]\s]+(?: \(root-commit\))? ([0-9a-f]{7,40})\]", re.MULTILINE)
_PR_URL = re.compile(r"https://(?:github\.com|gitlab\.com)/[\w.-]+/[\w.-]+/(?:pull|merge_requests)/\d+")
MAX_TOOL_TEXT = 20_000


def turn_tool_texts(session_state: Any) -> list[str]:
    """Tool results of the active turn. Used to tell copied text from the user's words."""
    start = int(getattr(session_state, "active_turn_start_message_index", 0))
    texts: list[str] = []
    for record in list(getattr(session_state, "message_records", []))[start:]:
        message = getattr(record, "message", {})
        if not isinstance(message, dict) or message.get("role") != "tool":
            continue
        text = _message_text(record)
        if text:
            texts.append(text[:MAX_TOOL_TEXT])
    return texts


def _result_texts(session_state: Any) -> list[str]:
    """Raw output strings of this turn's tool results, with line breaks intact."""
    start = int(getattr(session_state, "active_turn_start_step", 0))
    texts: list[str] = []
    for execution in getattr(session_state, "tool_executions", {}).values():
        result = execution.result
        if execution.step <= start or result is None:
            continue
        data = getattr(result, "data", None)
        values = [data] if isinstance(data, str) else list(data.values()) if isinstance(data, dict) else []
        values.append(getattr(result, "err", ""))
        texts.extend(value[:MAX_TOOL_TEXT] for value in values if isinstance(value, str) and value)
    return texts


def turn_links(session_state: Any) -> dict[str, list[str]]:
    """Commits and PRs this turn produced, read from tool output."""
    commits: list[str] = []
    prs: list[str] = []
    for text in _result_texts(session_state):
        commits.extend(match.group(1) for match in _COMMIT_LINE.finditer(text))
        prs.extend(match.group(0) for match in _PR_URL.finditer(text))
    links: dict[str, list[str]] = {}
    if commits:
        links["commits"] = list(dict.fromkeys(commits))[:20]
    if prs:
        links["prs"] = list(dict.fromkeys(prs))[:20]
    return links


def live_agent_tasks(session_state: Any, root_turn_id: str) -> bool:
    """True when that turn's task tree still has a non-terminal agent."""

    def live(nodes: list[dict[str, Any]]) -> bool:
        for node in nodes:
            if node.get("status") in _LIVE_AGENT_STATUSES:
                return True
            children = node.get("children")
            if isinstance(children, list) and live(children):
                return True
        return False

    tree = session_state.control_plane.tree(root_turn_id)
    return live(tree)


def flatten_agents(session_state: Any, root_turn_id: str) -> tuple[dict[str, Any], ...]:
    tree = session_state.control_plane.tree_summary(root_turn_id)

    def flatten(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        flattened: list[dict[str, Any]] = []
        for node in nodes:
            children = node.get("children", [])
            flattened.append({
                "id": node.get("id"),
                "parent_id": node.get("parent_id"),
                "depth": node.get("depth"),
                "task": str(node.get("task", ""))[:300],
                "status": node.get("status"),
                "steps_used": node.get("steps_used", 0),
                "total_tokens": node.get("total_tokens", 0),
                "result": str(node.get("result", ""))[:500],
                "error": str(node.get("error", ""))[:500],
            })
            if isinstance(children, list):
                flattened.extend(flatten(children))
        return flattened

    return tuple(flatten(tree)[:MAX_EPISODE_AGENTS])


def _evidence_id(prefix: str, raw: str, seen: set[str]) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]", "-", str(raw)).strip("-")[:100] or "item"
    base = f"ev-{prefix}-{safe}"
    if len(base) > 161:
        base = base[:161]
    candidate = base
    number = 2
    while candidate in seen or EVIDENCE_ID_RE.fullmatch(candidate) is None:
        suffix = f"-{number}"
        candidate = base[: 161 - len(suffix)] + suffix
        number += 1
        if number > 20:
            return ""
    return candidate


def _message_text(record: Any) -> str:
    message = getattr(record, "message", {})
    content = message.get("content") if isinstance(message, dict) else None
    return content if isinstance(content, str) else ""


def _tool_message_id(records: list[Any], start: int, call_id: str) -> str:
    for record in records[start:]:
        message = getattr(record, "message", {})
        if not isinstance(message, dict):
            continue
        if message.get("role") == "tool" and message.get("tool_call_id") == call_id:
            return str(getattr(record, "id", "") or "")
    return ""


def _command_and_subject(name: str, arguments: Any) -> tuple[str, str]:
    command, subject = tool_target(name, arguments)
    return bounded_masked_text(command, 300), bounded_masked_text(subject, 300)


def _exit_code(result: Any) -> int | None:
    data = getattr(result, "data", None)
    if not isinstance(data, dict):
        return None
    for key in ("returncode", "exit_code"):
        value = data.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def _plan_update(execution: Any) -> bool:
    result = execution.result
    return _tool_invocation(execution.call)[0] == "update_plan" and result is not None and bool(result.ok)


def _keep_within(payloads: list[dict[str, Any]], budget: int) -> list[dict[str, Any]]:
    """Fit tool observations to the budget: failures first, then the latest calls.

    The end of a long turn is where it succeeded or gave up, so the oldest
    successful calls are dropped first. Order is preserved.
    """
    if budget <= 0:
        return []
    if len(payloads) <= budget:
        return payloads
    failed = [index for index, item in enumerate(payloads) if item.get("ok") is False][-budget:]
    rest = [index for index in range(len(payloads)) if index not in set(failed)]
    chosen = set(failed) | set(rest[len(rest) - (budget - len(failed)):] if budget > len(failed) else [])
    return [item for index, item in enumerate(payloads) if index in chosen]


def turn_evidence(session_state: Any) -> tuple[dict[str, Any], ...]:
    """Locators and short facts for this turn. Secrets and full output stay out.

    ``ok`` is copied only when a tool result exists. It is the tool status,
    not a test verdict and not proof the user's goal was met.
    """
    start_message = int(getattr(session_state, "active_turn_start_message_index", 0))
    start_step = int(getattr(session_state, "active_turn_start_step", 0))
    records = list(getattr(session_state, "message_records", []))
    root_run_id, active_run_id = root_run_identity(session_state)
    session_id = str(getattr(session_state, "session_id", "") or "")
    refs: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(payload: dict[str, Any]) -> None:
        if len(refs) >= MAX_EPISODE_EVIDENCE:
            return
        evidence_id = str(payload.get("id") or "")
        if not evidence_id or evidence_id in seen:
            return
        seen.add(evidence_id)
        refs.append(payload)

    for record in records[start_message:]:
        if getattr(record, "source", "") not in USER_AUTHORED_SOURCES:
            continue
        text = _message_text(record)
        stripped = text.lstrip()
        if stripped.startswith(_RECALL_OR_HOOK_PREFIXES):
            continue
        evidence_id = _evidence_id("u", str(getattr(record, "id", "")), seen)
        summary = bounded_masked_text(text, MAX_EVIDENCE_TEXT)
        if not evidence_id:
            continue
        add({
            "id": evidence_id,
            "kind": "user_statement",
            "session_id": session_id,
            "root_run_id": root_run_id,
            "run_id": root_run_id,
            "message_id": str(getattr(record, "id", "") or ""),
            "summary": summary,
        })

    executions = sorted(
        (
            execution
            for execution in getattr(session_state, "tool_executions", {}).values()
            if execution.step > start_step
        ),
        key=lambda execution: (execution.step, execution.call.id),
    )
    tool_payloads: list[dict[str, Any]] = []
    for execution in executions:
        call = execution.call
        if _plan_update(execution):
            continue  # The episode keeps the plan itself; a plan update observes nothing.
        evidence_id = _evidence_id("t", call.id, seen)
        if not evidence_id:
            continue
        command, subject = _command_and_subject(call.name, call.arguments)
        result = execution.result
        error = ""
        exit_code = None
        ok = None
        if result is not None:
            ok = bool(result.ok)
            raw_error = result.err if result.ok else tool_failure_text(result.err, result.data)
            error = bounded_masked_text(raw_error, 400)
            exit_code = _exit_code(result)
        bits = []
        if command:
            bits.append(f"command={command}")
        if subject:
            bits.append(f"subject={subject}")
        if execution.status:
            bits.append(f"status={execution.status}")
        if exit_code is not None:
            bits.append(f"exit={exit_code}")
        if error:
            bits.append(f"error={error}")
        payload: dict[str, Any] = {
            "id": evidence_id,
            "kind": "tool_observation",
            "session_id": session_id,
            "root_run_id": root_run_id,
            "run_id": str(execution.run_id or active_run_id or ""),
            "message_id": _tool_message_id(records, start_message, call.id),
            "tool_call_id": str(call.id),
            "step_id": str(execution.step_id or ""),
            "summary": " ".join(bits)[:MAX_EVIDENCE_TEXT],
            "command": command,
            "subject": subject,
            "error_excerpt": error,
            "execution_status": str(execution.status or ""),
        }
        if ok is not None:
            payload["ok"] = ok
        if exit_code is not None:
            payload["exit_code"] = exit_code
        tool_payloads.append(payload)
    rejected = [
        turn for turn in getattr(session_state, "turns", [])
        if turn.step > start_step and turn.verification is not None and not turn.verification.approved
    ]
    budget = MAX_EPISODE_EVIDENCE - len(refs) - 1 - len(rejected)
    for payload in _keep_within(tool_payloads, budget):
        add(payload)

    final_turns = [
        turn
        for turn in getattr(session_state, "turns", [])
        if turn.step > start_step and turn.route == "final"
    ]
    if final_turns:
        turn = final_turns[-1]
        evidence_id = _evidence_id("a", turn.message_id, seen)
        text = ""
        for record in records:
            if getattr(record, "id", "") == turn.message_id:
                text = _message_text(record)
                break
        if evidence_id:
            add({
                "id": evidence_id,
                "kind": "assistant_statement",
                "session_id": session_id,
                "root_run_id": root_run_id,
                "run_id": str(turn.run_id or active_run_id or ""),
                "message_id": str(turn.message_id),
                "step_id": str(turn.step_id or ""),
                "summary": bounded_masked_text(text, MAX_EVIDENCE_TEXT),
            })

    # An approved completion check carries no information; only rejections do.
    for turn in rejected:
        if len(refs) >= MAX_EPISODE_EVIDENCE:
            break
        evidence_id = _evidence_id("v", turn.step_id or f"step-{turn.step}", seen)
        if not evidence_id:
            continue
        issues = turn.verification.issues or []
        issue_text = bounded_masked_text(
            "; ".join(
                str(issue.get("message") or issue.get("code") or "")
                if isinstance(issue, dict)
                else str(issue)
                for issue in issues
            ),
            400,
        )
        summary = f"approved={turn.verification.approved}"
        if issue_text:
            summary += f" issues={issue_text}"
        add({
            "id": evidence_id,
            "kind": "verification_record",
            "session_id": session_id,
            "root_run_id": root_run_id,
            "run_id": str(turn.run_id or ""),
            "message_id": str(turn.message_id or ""),
            "step_id": str(turn.step_id or ""),
            "summary": summary[:MAX_EVIDENCE_TEXT],
            "error_excerpt": issue_text,
        })
    return tuple(refs)


def _tool_invocation(call: Any) -> tuple[str, dict]:
    args = call.arguments if isinstance(call.arguments, dict) else {}
    if call.name == "call_tool":
        inner = args.get("arguments")
        return str(args.get("name") or "").strip(), inner if isinstance(inner, dict) else {}
    return call.name, args


def turn_asked_user(session_state: Any) -> bool:
    start = int(getattr(session_state, "active_turn_start_step", 0))
    return any(
        execution.step > start and _tool_invocation(execution.call)[0] == "ask_user"
        for execution in getattr(session_state, "tool_executions", {}).values()
    )


def turn_write_results(session_state: Any) -> list[dict[str, Any]]:
    """Successful fact write results for this turn, including deferred calls."""
    start = int(getattr(session_state, "active_turn_start_step", 0))
    results = []
    for execution in getattr(session_state, "tool_executions", {}).values():
        if execution.step <= start or _tool_invocation(execution.call)[0] != "memory_write":
            continue
        result = execution.result
        if result is not None and result.ok and isinstance(result.data, dict):
            results.append(result.data)
    return results


def _written_facts(data: Any) -> tuple[dict, ...]:
    if not isinstance(data, dict):
        return ()
    items = data.get("facts", [data.get("fact")])
    return tuple(item for item in items if isinstance(item, dict)) if isinstance(items, list) else ()


@dataclass(frozen=True)
class MemoryWrites:
    targets: tuple[dict, ...]
    rejected: bool


def _about_matter(name: str, args: dict[str, Any]) -> bool:
    """Noting a matter saves no fact: how far it is, and the rest of the turn, is still read afterwards."""
    return (name == "memory_write" and args.get("kind") == "matter") or (
        name == "memory_update" and str(args.get("id", "")).startswith("m-")
    )


def memory_only_writes(session_state: Any) -> MemoryWrites | None:
    """Distinguish a pure write turn from a turn with independent work."""
    start = int(getattr(session_state, "active_turn_start_step", 0))
    targets = []
    attempted = rejected = False
    for execution in getattr(session_state, "tool_executions", {}).values():
        if execution.step <= start:
            continue
        name, args = _tool_invocation(execution.call)
        if name in MEMORY_LOOKUPS or _about_matter(name, args):
            continue
        if name not in {"memory_write", "memory_update"}:
            return None
        result = execution.result
        if result is None or not result.ok:
            attempted = True
            # With no arguments there was no proposed content to withhold.
            rejected |= bool(args)
            continue
        items = _written_facts(result.data)
        if not items or any(not item.get("id") or not item.get("space_id") for item in items):
            # Historical bare success logs carry neither inputs nor ids.
            rejected |= bool(args)
            continue
        targets.extend(items)
    if attempted or rejected or targets:
        return MemoryWrites(tuple(targets), rejected)
    return None


def turn_handled_facts(session_state: Any) -> tuple[str, ...]:
    """Facts the agent wrote or updated this turn, from tool results only."""
    start = int(getattr(session_state, "active_turn_start_step", 0))
    ids: list[str] = []
    executions = sorted(getattr(session_state, "tool_executions", {}).values(), key=lambda item: item.step)
    for execution in executions:
        if execution.step <= start or execution.result is None or not execution.result.ok:
            continue
        if _tool_invocation(execution.call)[0] not in ("memory_write", "memory_update"):
            continue
        for fact in _written_facts(execution.result.data):
            if isinstance(fact.get("id"), str) and fact["id"] not in ids:
                ids.append(fact["id"])
    return tuple(ids)


def turn_forgot_memory(session_state: Any) -> bool:
    """A successful forget cancels queued work even on a topic-switching turn."""
    start = int(getattr(session_state, "active_turn_start_step", 0))
    return any(
        execution.step > start
        and _tool_invocation(execution.call)[0] == "memory_forget"
        and execution.result is not None and execution.result.ok
        for execution in getattr(session_state, "tool_executions", {}).values()
    )


def _names_topic(value: str, topic: str) -> bool:
    try:
        return bool(topic) and personal_space_id(value.removeprefix("personal:")) == topic
    except SpaceError:
        return False


def turn_memory_activity(session_state: Any, topic: str = "") -> str:
    """Freeze memory operations independently of the bounded episode tool list.

    "personal_space" means the turn touched a personal topic other than ``topic``,
    the one it belongs to, so it cannot be kept as part of where it took place.
    """
    # A direct switch or lookup may need no tool call, including on exit.
    request = turn_topic_request(session_state)
    if request and request.action in ("enter", "leave", "save", "restricted") and (
        request.action in ("leave", "restricted") or request.space_id != topic
    ):
        return "personal_space"

    def foreign(space_id: Any) -> bool:
        return str(space_id).startswith("personal:") and space_id != topic

    reason = ""
    start = int(getattr(session_state, "active_turn_start_step", 0))
    for execution in getattr(session_state, "tool_executions", {}).values():
        if execution.step <= start:
            continue
        name, args = _tool_invocation(execution.call)
        if not name.startswith("memory_"):
            continue
        if name == "memory_space" and args.get("action") in ("enter", "leave") and not (
            args["action"] == "enter" and _names_topic(str(args.get("name") or ""), topic)
        ):
            return "personal_space"
        if name == "memory_write":
            space = str(args.get("space") or "").strip()
            if space not in ("", "current", "default", "repo", "project", "global") and not (
                space.startswith("repo:") or _names_topic(space, topic)
            ):
                return "personal_space"
        if name in FACT_OPERATIONS and not _about_matter(name, args) and execution.result is not None and execution.result.ok:
            if name == "memory_forget":
                return "forgotten"
            reason = "fact_already_handled"
        data = getattr(execution.result, "data", None)
        if not isinstance(data, dict):
            continue
        if name == "memory_search" and any(foreign(s) for s in data.get("spaces", ())):
            return "personal_space"
        if data.get("other_projects"):
            return "other_projects"
        items = [data.get("fact"), data.get("matter"), data.get("episode"), *(data.get("results") or [])]
        if any(isinstance(item, dict) and foreign(item.get("space_id") or item.get("topic")) for item in items):
            return "personal_space"
    return reason


def turn_tools(session_state: Any) -> tuple[dict[str, Any], ...]:
    start = int(getattr(session_state, "active_turn_start_step", 0))
    executions = sorted(
        (
            execution
            for execution in getattr(session_state, "tool_executions", {}).values()
            if execution.step > start and not _about_matter(*_tool_invocation(execution.call))
        ),
        key=lambda execution: execution.step,
    )[:MAX_EPISODE_TOOLS]
    return tuple(
        {
            "step": execution.step,
            "name": execution.call.name,
            "status": execution.status,
            "ok": execution.result.ok if execution.result is not None else False,
            "error": (
                mask_secrets(execution.result.err)[:500]
                if execution.result is not None and execution.result.err
                else ""
            ),
        }
        for execution in executions
    )


def turn_verification(session_state: Any) -> tuple[dict[str, Any], ...]:
    start = int(getattr(session_state, "active_turn_start_step", 0))
    return tuple(
        {
            "step": turn.step,
            "approved": turn.verification.approved,
            "issues": turn.verification.issues,
        }
        for turn in getattr(session_state, "turns", [])
        if turn.step > start and turn.verification is not None
    )


def turn_usage(session_state: Any) -> dict[str, int]:
    start = int(getattr(session_state, "active_turn_start_step", 0))
    current_turns = [
        turn for turn in getattr(session_state, "turns", []) if turn.step > start
    ]
    return {
        "prompt_tokens": sum(
            turn.usage.prompt_tokens for turn in current_turns if turn.usage is not None
        ),
        "completion_tokens": sum(
            turn.usage.completion_tokens for turn in current_turns if turn.usage is not None
        ),
        "total_tokens": sum(
            turn.usage.total_tokens for turn in current_turns if turn.usage is not None
        ),
    }


def terminal_status(
    session_state: Any,
    *,
    termination_reason: str | None = None,
) -> tuple[str, str]:
    """Map a run finish onto episode status. Step exhaustion stays failed/max_steps."""
    run = session_state.active_run() or session_state.current_run()
    run_status = run.status if run is not None else "failed"
    error = run.error if run is not None else ""
    reason = termination_reason or ""
    if reason == "max_steps" or error == "max steps reached" or run_status == "max_steps":
        return "failed", "max_steps"
    if run_status == "completed":
        return "completed", reason
    if run_status == "cancelled":
        return "cancelled", reason or "cancelled"
    if run_status == "interrupted":
        return "failed", reason or "interrupted"
    return "failed", reason or "failed"


def bounded_outcome(final_answer: str | None) -> str:
    """Store the delivered answer, credentials masked. Absence is an empty outcome."""
    if not isinstance(final_answer, str) or not final_answer.strip():
        return ""
    return mask_secrets(final_answer)[:MAX_EPISODE_OUTCOME_CHARS]


def current_goal(session_state: Any) -> str:
    goal_reader = getattr(session_state, "current_goal", None)
    goal = str(goal_reader() if callable(goal_reader) else "")
    return mask_secrets(goal)[:MAX_EPISODE_GOAL_CHARS]


def root_run_identity(session_state: Any) -> tuple[str, str]:
    run = session_state.active_run() or session_state.current_run()
    if run is None:
        return "", ""
    root_run_id = str(run.root_run_id or run.run_id)
    return root_run_id, str(run.run_id)


def sync_snapshot_agents(snapshot: dict[str, Any], session_state: Any) -> None:
    """Refresh agent status from that turn's task tree only.

    Goal, plan, and tool records on the snapshot are left unchanged.
    """
    root_turn_id = str(snapshot.get("root_turn_id") or "")
    current = {
        agent["id"]: agent
        for agent in flatten_agents(session_state, root_turn_id)
        if agent.get("id")
    }
    episode = snapshot.get("episode")
    if not isinstance(episode, dict):
        return
    agents = episode.get("agents")
    if not isinstance(agents, list):
        return
    updated: list[dict[str, Any]] = []
    for agent in agents:
        if not isinstance(agent, dict):
            continue
        match = current.get(agent.get("id"))
        if match is None:
            updated.append(agent)
            continue
        updated.append({
            **agent,
            "status": match.get("status"),
            "result": match.get("result") or agent.get("result") or "",
            "error": match.get("error") or "",
            "steps_used": match.get("steps_used", agent.get("steps_used", 0)),
        })
    episode["agents"] = updated


def apply_task_update(snapshot: dict[str, Any], task: dict[str, Any]) -> None:
    """Apply one background notification onto the stored agent row."""
    episode = snapshot.get("episode")
    if not isinstance(episode, dict):
        return
    task_id = task.get("id")
    agents = episode.get("agents")
    if not isinstance(agents, list) or not task_id:
        return
    found = False
    updated: list[dict[str, Any]] = []
    for agent in agents:
        if isinstance(agent, dict) and agent.get("id") == task_id:
            found = True
            updated.append({
                **agent,
                "status": task.get("status", agent.get("status")),
                "result": str(task.get("result") or agent.get("result") or "")[:500],
                "error": str(task.get("error") or agent.get("error") or "")[:500],
            })
        elif isinstance(agent, dict):
            updated.append(agent)
    if not found:
        updated.append({
            "id": task_id,
            "parent_id": task.get("parent_id"),
            "depth": task.get("depth", 1),
            "task": str(task.get("task") or "")[:300],
            "status": task.get("status"),
            "steps_used": task.get("steps_used", 0),
            "total_tokens": task.get("total_tokens", 0),
            "result": str(task.get("result") or "")[:500],
            "error": str(task.get("error") or "")[:500],
        })
    episode["agents"] = updated[:MAX_EPISODE_AGENTS]


__all__ = [
    "FACT_OPERATIONS",
    "MEMORY_LOOKUPS",
    "apply_task_update",
    "bounded_outcome",
    "current_goal",
    "flatten_agents",
    "live_agent_tasks",
    "real_user_texts",
    "root_run_identity",
    "sync_snapshot_agents",
    "terminal_status",
    "turn_asked_user",
    "turn_evidence",
    "turn_forgot_memory",
    "turn_handled_facts",
    "turn_pauses_memory",
    "turn_tools",
    "turn_usage",
    "turn_verification",
    "turn_write_results",
]
