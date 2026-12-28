"""Made-up homes of Claude Code and Codex, in the layout those write."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def stamp(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")


def write(path: Path, content: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return path


def write_rows(path: Path, rows: list[dict[str, Any]], at: float) -> Path:
    write(path, "".join(json.dumps(row) + "\n" for row in rows))
    os.utime(path, (at, at))
    return path


def claude_row(kind: str, identity: str, parent: str | None, content: object, at: float, **more: Any) -> dict[str, Any]:
    message: dict[str, Any] = {"role": kind, "content": content}
    if kind == "assistant":
        message["id"] = more.pop("message_id", f"msg_{identity}")
    return {"type": kind, "uuid": identity, "parentUuid": parent, "timestamp": stamp(at), "message": message, **more}


def claude_home(home: Path, project: Path, *, now: float | None = None) -> Path:
    at = (now or time.time()) - 3600
    root = home / ".claude"
    write(root / "CLAUDE.md", "# How I work\n\n- Answer briefly.\n- See @notes.md\n")
    write(root / "notes.md", "notes")
    write(root / "settings.json", {
        "model": "opus", "env": {"SOME_KEY": "x"},
        "permissions": {"allow": ["Bash(git log:*)", "Bash(no-such-tool:*)", "WebFetch(domain:docs.python.org)", "Bash(git * main)"],
                        "deny": ["Bash(git push:*)", "Read(./.env)"], "defaultMode": "acceptEdits"},
        "hooks": {"PostToolUse": [{"matcher": "Edit|Write", "hooks": [{"type": "command", "command": "npm run format"}]}]},
    })
    write(root / "skills" / "release" / "SKILL.md", "---\nname: release\ndescription: Prepare a release\n---\n\nWrite the notes.\n")
    write(root / "skills" / "release" / "template.md", "# Notes\n")
    write(root / "commands" / "tidy.md", "---\ndescription: Tidy the code\n---\n\nTidy $ARGUMENTS.\n")
    write(root / "agents" / "reviewer.md", "---\nname: reviewer\ndescription: Reviews changes\ntools: Read, Grep\n---\n\nReview it.\n")
    write(home / ".claude.json", {
        "mcpServers": {"docs": {"type": "http", "url": "https://mcp.example.com/docs"}},
        "projects": {str(project): {"mcpServers": {"shop-db": {"command": "npx", "args": ["-y", "shop-db"]}}}},
    })
    shared = {"cwd": str(project), "sessionId": "one", "isSidechain": False, "entrypoint": "cli"}
    rows = [
        claude_row("user", "u1", None, "Why is the total of the cart wrong?", at, **shared),
        claude_row("assistant", "a1", "u1", [{"type": "text", "text": "I look at the code."}], at + 2, message_id="m1", **shared),
        claude_row("assistant", "a2", "a1", [{"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "src/cart.js"}}],
                   at + 3, message_id="m1", **shared),
        claude_row("assistant", "a3", "a2", [{"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "node --test"}}],
                   at + 3, message_id="m1", **shared),
        # The answer to the first call hangs on its own row, beside the path to the last one.
        claude_row("user", "r1", "a2", [{"type": "tool_result", "tool_use_id": "t1", "content": "let sum = 0;"}], at + 4, **shared),
        claude_row("user", "r2", "a3", [{"type": "tool_result", "tool_use_id": "t2", "content": "1 failed", "is_error": True}],
                   at + 5, **shared),
        claude_row("assistant", "a4", "r2", [{"type": "text", "text": "Decimals are added up."}], at + 6, **shared),
        # Went back and asked something else instead.
        claude_row("user", "u2", "a4", "Leave it.", at + 7, **shared),
        claude_row("user", "u3", "a4", [{"type": "text", "text": "<system-reminder>be quick</system-reminder>\nFix it."}], at + 8, **shared),
        claude_row("assistant", "a5", "u3", [{"type": "text", "text": "Fixed: it adds up cents now."}], at + 20, **shared),
        {"type": "ai-title", "aiTitle": "Fix the cart total", "sessionId": "one"},
    ]
    write_rows(root / "projects" / "shop" / "one.jsonl", rows, at + 20)
    gone = [claude_row("user", "g1", None, "Old folder", at, **{**shared, "cwd": str(home / "gone")})]
    write_rows(root / "projects" / "gone" / "two.jsonl", gone, at)
    script = [claude_row("user", "s1", None, "From a script", at, **{**shared, "entrypoint": "sdk-py"})]
    write_rows(root / "projects" / "shop" / "three.jsonl", script, at)
    write_rows(root / "projects" / "shop" / "old.jsonl", rows, at - 90 * 24 * 3600)
    return root


def codex_home(home: Path, project: Path, *, now: float | None = None) -> Path:
    at = (now or time.time()) - 7200
    root = home / ".codex"
    write(root / "AGENTS.md", "Prefer small commits.\n")
    write(root / "config.toml", (
        'model = "gpt-6"\nsandbox_mode = "workspace-write"\n\n[mcp_servers.tickets]\nurl = "https://mcp.example.com/tickets"\n'
        'bearer_token_env_var = "TICKETS_TOKEN"\ntool_timeout_sec = 30\n\n[mcp_servers.docs]\ncommand = "docs-mcp"\n'
        'env_vars = ["DOCS_HOME"]\nenabled_tools = ["search"]\n'
    ))
    write(root / "rules" / "default.rules", (
        'prefix_rule(pattern=["git", "fetch", "origin"], decision="allow")\n'
        'prefix_rule(pattern=["git", "push"], decision="prompt")\n'
        'prefix_rule(pattern=["rm", ["-r", "-rf"]], decision="forbidden")\n'
    ))
    write(root / "prompts" / "Weekly Report.md", "Sum up the week.\n")
    write(root / "agents" / "tester.toml", 'name = "tester"\ndescription = "Runs tests"\ndeveloper_instructions = "Run them."\n')
    write(root / "session_index.jsonl", json.dumps({"id": "c1", "thread_name": "Add coupons"}) + "\n")

    def row(kind: str, payload: dict[str, Any], after: float) -> dict[str, Any]:
        return {"timestamp": stamp(at + after), "type": kind, "payload": payload}

    def said(role: str, text: str, after: float) -> dict[str, Any]:
        part = "input_text" if role == "user" else "output_text"
        return row("response_item", {"type": "message", "role": role, "content": [{"type": part, "text": text}]}, after)

    rows = [
        row("session_meta", {"id": "c1", "cwd": str(project), "source": "cli"}, 0),
        said("user", "<environment_context>\n<cwd>x</cwd>\n</environment_context>", 0),
        said("user", "Add a coupon code.", 1),
        said("assistant", "I add it.", 2),
        row("response_item", {"type": "function_call", "name": "exec_command", "call_id": "k1", "arguments": '{"cmd": "npm test"}'}, 3),
        row("response_item", {"type": "function_call_output", "call_id": "k1", "output": "ok"}, 5),
        row("response_item", {"type": "custom_tool_call", "name": "apply_patch", "call_id": "k2", "input": "*** Begin Patch"}, 6),
        row("event_msg", {"type": "turn_aborted", "reason": "interrupted"}, 7),
        said("user", "Go on.", 8),
        said("assistant", "Done.", 9),
        said("user", "Never mind this.", 10),
        said("assistant", "Fine.", 11),
        row("event_msg", {"type": "thread_rolled_back", "num_turns": 1}, 12),
    ]
    day = root / "sessions" / "2026" / "12" / "27"
    write_rows(day / "rollout-c1.jsonl", rows, at + 12)
    write_rows(day / "rollout-sub.jsonl", [
        row("session_meta", {"id": "c2", "cwd": str(project), "source": {"subagent": {}}}, 0), said("user", "part", 1),
    ], at)
    write_rows(day / "rollout-empty.jsonl", [row("session_meta", {"id": "c1", "cwd": str(project), "source": "cli"}, 0)], at)
    return root
