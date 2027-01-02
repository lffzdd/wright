#!/usr/bin/env python3
"""Record deterministic bilingual demo fixtures from the real Wright Web backend.

Replays the real gpt-6-luna turns saved in `scripts/demo_scripts.json` against the
current Wright Web server (isolated HOME & WRIGHT_HOME, zero network / API keys),
capturing authentic HTTP snapshots, WebSocket events, blocks, presets, subagent
timelines, and logged model requests into `web/demo-data/demo-fixture.<locale>.json`.

Usage:
    uv run python scripts/record_demo.py
    uv run python scripts/record_demo.py --locales en zh-CN
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

import httpx
from websockets.sync.client import connect as ws_connect

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKSPACES_ROOT = REPO_ROOT / "scripts" / "demo_workspace"
SCRIPTS_PATH = REPO_ROOT / "scripts" / "demo_scripts.json"
DEFAULT_OUT_DIR = REPO_ROOT / "web" / "demo-data"

INTERNAL_MODEL = "demo-model"
DISPLAY_MODEL = "gpt-6-luna"
DEMO_EMAIL = "demo@williamlao.com"
DISPLAY_WORKSPACE = "/workspace/ledger"
DISPLAY_HOME = "/home/demo"
UNITTEST_CMD = "python3 -m unittest discover -s tests -v"

FIXED_SUMMARY = {
    "en": (
        '"""Balance and category totals."""\n\n'
        "from __future__ import annotations\n\n"
        "from decimal import Decimal\n\n"
        "from .models import Entry\n\n\n"
        "def balance(entries: list[Entry]) -> str:\n"
        '    """Income minus expenses."""\n'
        '    total = Decimal("0")\n'
        "    for entry in entries:\n"
        '        total += entry.amount if entry.kind == "income" else -entry.amount\n'
        '    return f"{total:.2f}"\n\n\n'
        "def by_category(entries: list[Entry]) -> dict[str, str]:\n"
        '    """Total spend per expense category, sorted from largest to smallest."""\n'
        "    totals: dict[str, Decimal] = {}\n"
        "    for entry in entries:\n"
        '        if entry.kind == "expense":\n'
        '            totals[entry.category] = totals.get(entry.category, Decimal("0")) + entry.amount\n'
        "    ordered = sorted(totals.items(), key=lambda item: item[1], reverse=True)\n"
        '    return {category: f"{total:.2f}" for category, total in ordered}\n'
    ),
    "zh-CN": (
        '"""余额和分类汇总。"""\n\n'
        "from __future__ import annotations\n\n"
        "from decimal import Decimal\n\n"
        "from .models import Entry\n\n\n"
        "def balance(entries: list[Entry]) -> str:\n"
        '    """收入减支出。"""\n'
        '    total = Decimal("0")\n'
        "    for entry in entries:\n"
        '        total += entry.amount if entry.kind == "income" else -entry.amount\n'
        '    return f"{total:.2f}"\n\n\n'
        "def by_category(entries: list[Entry]) -> dict[str, str]:\n"
        '    """每个支出分类花了多少钱，按金额从大到小排列。"""\n'
        "    totals: dict[str, Decimal] = {}\n"
        "    for entry in entries:\n"
        '        if entry.kind == "expense":\n'
        '            totals[entry.category] = totals.get(entry.category, Decimal("0")) + entry.amount\n'
        "    ordered = sorted(totals.items(), key=lambda item: item[1], reverse=True)\n"
        '    return {category: f"{total:.2f}" for category, total in ordered}\n'
    ),
}


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _prepare_workspace(locale: str, dst: Path, *, dirty_fix: bool = False) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        WORKSPACES_ROOT / locale,
        dst,
        ignore=shutil.ignore_patterns(".git", ".venv", ".pytest_cache", "__pycache__"),
    )
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=dst, check=True)
    subprocess.run(["git", "config", "user.email", "william@williamlao.com"], cwd=dst, check=True)
    subprocess.run(["git", "config", "user.name", "William Lao"], cwd=dst, check=True)
    subprocess.run(["git", "add", "-A"], cwd=dst, check=True)
    subprocess.run(["git", "commit", "-qm", "init ledger demo"], cwd=dst, check=True)
    if dirty_fix:
        (dst / "ledger" / "summary.py").write_text(FIXED_SUMMARY[locale], encoding="utf-8")


def _sanitize(value: Any, replacements: list[tuple[str, str]]) -> Any:
    if isinstance(value, str):
        text = value
        for old, new in replacements:
            if old:
                text = text.replace(old, new)
        return text
    if isinstance(value, list):
        return [_sanitize(item, replacements) for item in value]
    if isinstance(value, dict):
        return {
            (_sanitize(k, replacements) if isinstance(k, str) else k): _sanitize(v, replacements)
            for k, v in value.items()
        }
    return value


class ReplayLLMServer:
    """In-process OpenAI-compatible SSE server replaying captured gpt-6-luna turns."""

    def __init__(self) -> None:
        from wright.core.loopback import ThreadingLoopbackHTTPServer

        self.port = _free_port()
        self._lock = threading.Lock()
        self._main: list[dict[str, Any]] = []
        self._sub: list[dict[str, Any]] = []
        self._aux_selected_facts: list[str] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def do_GET(self) -> None:
                body = json.dumps({"object": "list", "data": [{"id": INTERNAL_MODEL, "object": "model"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(length))
                reply = owner._next_reply(req)
                usage = reply.get("usage") or {"prompt_tokens": 2500, "completion_tokens": 80, "total_tokens": 2580}
                finish = reply.get("finish_reason") or ("tool_calls" if reply.get("tool_calls") else "stop")
                if not req.get("stream"):
                    msg: dict[str, Any] = {"role": "assistant", "content": reply.get("content") or None}
                    if reply.get("tool_calls"):
                        msg["tool_calls"] = [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {"name": tc["name"], "arguments": tc.get("arguments", "{}")},
                            }
                            for tc in reply["tool_calls"]
                        ]
                    payload = {
                        "id": "demo-chat",
                        "object": "chat.completion",
                        "created": 0,
                        "model": INTERNAL_MODEL,
                        "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                        "usage": usage,
                    }
                    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return

                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                write = self.wfile.write

                def chunk(delta: dict[str, Any], fin: str | None = None, u: dict[str, Any] | None = None) -> bytes:
                    body: dict[str, Any] = {
                        "id": "demo-chat",
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": INTERNAL_MODEL,
                        "choices": [{"index": 0, "delta": delta, "finish_reason": fin}],
                    }
                    if u is not None:
                        body["choices"] = []
                        body["usage"] = u
                    return f"data: {json.dumps(body, ensure_ascii=False)}\n\n".encode()

                reasoning = str(reply.get("reasoning") or "")
                if reasoning:
                    for start in range(0, len(reasoning), 16):
                        write(chunk({"role": "assistant", "reasoning_content": reasoning[start : start + 16]}))
                content = str(reply.get("content") or "")
                for start in range(0, len(content), 10):
                    write(chunk({"content": content[start : start + 10]}))
                for pos, tc in enumerate(reply.get("tool_calls") or []):
                    args = str(tc.get("arguments") or "{}")
                    write(
                        chunk(
                            {
                                "tool_calls": [
                                    {
                                        "index": pos,
                                        "id": tc["id"],
                                        "type": "function",
                                        "function": {"name": tc["name"], "arguments": ""},
                                    }
                                ]
                            }
                        )
                    )
                    for start in range(0, max(len(args), 1), 32):
                        write(chunk({"tool_calls": [{"index": pos, "function": {"arguments": args[start : start + 32]}}]}))
                write(chunk({}, finish))
                write(chunk({}, u=usage))
                write(b"data: [DONE]\n\n")
                self.wfile.flush()

        self._server = ThreadingLoopbackHTTPServer(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def load(
        self,
        main_turns: list[dict[str, Any]],
        sub_turns: list[dict[str, Any]] | None = None,
        *,
        aux_selected_facts: list[str] | None = None,
    ) -> None:
        with self._lock:
            self._main = list(main_turns)
            self._sub = list(sub_turns or [])
            self._aux_selected_facts = list(aux_selected_facts or [])

    def _next_reply(self, req: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            tools = req.get("tools") or []
            if not tools:
                return {
                    "content": json.dumps({"selected_facts": self._aux_selected_facts, "selected_episodes": []}),
                    "finish_reason": "stop",
                    "usage": {"prompt_tokens": 420, "completion_tokens": 18, "total_tokens": 438},
                }
            tool_names = {
                str((t.get("function") or {}).get("name") or t.get("name") or "")
                for t in tools
                if isinstance(t, dict)
            }
            # Subagents never receive `spawn_agent`, making lane routing deterministic.
            is_subagent = bool(self._sub) and "spawn_agent" not in tool_names
            queue = self._sub if is_subagent else self._main
            if queue:
                return queue.pop(0)
            return {"content": "SCRIPT EXHAUSTED", "finish_reason": "stop"}


class RecordedServer:
    """Manages one isolated Wright Web server backed by our in-process ReplayLLMServer."""

    def __init__(self, root: Path, workspace: Path, locale: str, llm_port: int) -> None:
        self.root = root
        self.workspace = workspace
        self.locale = locale
        self.fake_home = root / "fake_home"
        self.wright_home = self.fake_home / ".wright"
        self.log_file = root / "web.log"
        self.llm_port = llm_port
        self.web_port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.web_port}"
        self.ws_base = f"ws://127.0.0.1:{self.web_port}"
        self.web_proc: subprocess.Popen[bytes] | None = None
        self.client: httpx.Client | None = None
        self.cookie_header = ""

    def start(self) -> None:
        (self.wright_home / "cache" / "models").mkdir(parents=True, exist_ok=True)
        (self.wright_home / "permission_settings.json").write_text(
            json.dumps({"version": 2, "mode": "default"}), encoding="utf-8"
        )
        (self.wright_home / "settings.json").write_text(
            json.dumps(
                {
                    "llm": {"model": INTERNAL_MODEL, "memory_model": INTERNAL_MODEL},
                    "memory": {"enabled": True},
                    "logging": {"request_days": 7},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (self.wright_home / "providers.json").write_text(
            json.dumps(
                {"providers": {"demo": {"name": "OpenAI", "base_url": f"http://127.0.0.1:{self.llm_port}/v1"}}}
            ),
            encoding="utf-8",
        )
        (self.wright_home / "cache" / "models" / "demo.json").write_text(
            json.dumps({"models": [INTERNAL_MODEL], "fetched_at": time.time(), "error": ""}),
            encoding="utf-8",
        )
        web_env = {
            **os.environ,
            "HOME": str(self.fake_home),
            "WRIGHT_HOME": str(self.wright_home),
            "PYTHONPATH": str(REPO_ROOT / "src"),
            "DEMO_API_KEY": "sk-demo-recorded",
            "OPENAI_MODEL": INTERNAL_MODEL,
            "WRIGHT_KEY_STORAGE": "file",
            "SHELL": "/bin/sh",
        }
        for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
            web_env.pop(key, None)

        with self.log_file.open("wb") as out:
            self.web_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "wright.main",
                    "--ui",
                    "web",
                    "--no-open",
                    "--web-port",
                    str(self.web_port),
                    "--workspace",
                    str(self.workspace),
                    "--interface-language",
                    self.locale,
                ],
                env=web_env,
                stdout=out,
                stderr=subprocess.STDOUT,
            )

        sign_in_url = self._wait_web_url()
        token = sign_in_url.split("#bootstrap=", 1)[1].split("&", 1)[0]
        self.client = httpx.Client(base_url=self.base_url, headers={"Origin": self.base_url}, timeout=30.0)
        resp = self.client.post("/api/v1/auth/exchange", json={"token": token})
        resp.raise_for_status()
        self.cookie_header = "; ".join(f"{k}={v}" for k, v in self.client.cookies.items())

    def stop(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None
        if self.web_proc is not None and self.web_proc.poll() is None:
            self.web_proc.terminate()
            try:
                self.web_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.web_proc.kill()

    def get(self, path: str) -> Any:
        assert self.client is not None
        resp = self.client.get(path)
        if resp.is_error:
            raise RuntimeError(f"GET {path} -> {resp.status_code}: {resp.text}")
        return resp.json()

    def try_get(self, path: str) -> Any | None:
        assert self.client is not None
        resp = self.client.get(path)
        return None if resp.is_error else resp.json()

    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        assert self.client is not None
        resp = self.client.post(path, json=body if body is not None else {})
        if resp.is_error:
            raise RuntimeError(f"POST {path} -> {resp.status_code}: {resp.text}")
        return resp.json()

    def put(self, path: str, body: dict[str, Any]) -> Any:
        assert self.client is not None
        resp = self.client.put(path, json=body)
        if resp.is_error:
            raise RuntimeError(f"PUT {path} -> {resp.status_code}: {resp.text}")
        return resp.json()

    def _wait_web_url(self) -> str:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            text = self.log_file.read_text(encoding="utf-8", errors="replace")
            if match := re.search(r"Wright Web: (\S+)", text):
                return match.group(1)
            if self.web_proc is not None and self.web_proc.poll() is not None:
                raise RuntimeError(f"wright web exited early:\n{text}")
            time.sleep(0.15)
        raise RuntimeError(f"timed out waiting for wright web:\n{self.log_file.read_text()}")


def _seed_defaults(server: RecordedServer, project_id: str, locale: str) -> str:
    server.post(
        f"/api/v1/workspaces/{project_id}/settings/permissions/allow",
        {"scope": "project", "resource": {"kind": "command", "command": UNITTEST_CMD}, "confirm": True},
    )
    if locale == "en":
        rule_text = (
            "In the Ledger project, always use decimal.Decimal for monetary calculations—never float—"
            "and format API money values as two-decimal strings."
        )
        rule_why = "Avoid binary floating-point rounding drift in balances and category totals."
        email_text = f"My personal email address is {DEMO_EMAIL}."
        email_why = "Personal contact email; only share externally when explicitly approved."
    else:
        rule_text = "小账本项目中，所有金额计算一律使用 decimal.Decimal，禁止使用 float；API 金额字段统一返回保留两位小数的字符串。"
        rule_why = "避免金额浮点精度误差，保证账目展示一致。"
        email_text = f"我的个人邮箱是 {DEMO_EMAIL}。"
        email_why = "个人联系邮箱，仅在明确授权后才可写入外部共享文件。"

    server.post(
        f"/api/v1/workspaces/{project_id}/memory/facts",
        {"content": rule_text, "kind": "constraint", "subject": "project", "space": "project", "why": rule_why, "pin": True},
    )
    created = server.post(
        f"/api/v1/workspaces/{project_id}/memory/facts",
        {"content": email_text, "kind": "fact", "subject": "user", "space": "global", "why": email_why, "pin": False},
    )
    fact_id = str(created.get("id") or created.get("fact", {}).get("id") or "")
    if not fact_id:
        mem = server.get(f"/api/v1/workspaces/{project_id}/memory")
        for item in mem.get("facts", []):
            if DEMO_EMAIL in str(item.get("content", "")):
                fact_id = str(item["id"])
                break
    return fact_id


def _capture_tree_and_files(server: RecordedServer, project_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    trees: dict[str, Any] = {}
    files: dict[str, Any] = {}

    def walk(rel: str) -> None:
        listing = server.get(f"/api/v1/workspaces/{project_id}/tree?path={rel}")
        trees[rel] = listing
        for entry in listing.get("entries", []):
            if entry.get("ignored"):
                continue
            path = str(entry["path"])
            if entry.get("kind") == "dir":
                walk(path)
            else:
                files[path] = server.get(f"/api/v1/workspaces/{project_id}/file?path={path}")

    walk("")
    return trees, files


def _capture_bootstrap(server: RecordedServer, project_id: str, locale: str) -> dict[str, Any]:
    server.put("/api/v1/preferences", {"interface_language": locale, "theme": "light"})
    trees, files = _capture_tree_and_files(server, project_id)

    # Generic read-only GET route map so new panels (Works, Blocks, Fonts, Reminders, Branches...) work automatically.
    routes: dict[str, Any] = {}
    route_paths = [
        "/api/v1/works",
        f"/api/v1/workspaces/{project_id}/works/recent",
        "/api/v1/settings/blocks",
        f"/api/v1/workspaces/{project_id}/settings/blocks",
        "/api/v1/settings/fonts",
        "/api/v1/settings/release/newer",
        "/api/v1/reminders",
        f"/api/v1/workspaces/{project_id}/branches",
        "/api/v1/settings/knowledge/status",
        f"/api/v1/workspaces/{project_id}/settings/knowledge/status",
        "/api/v1/settings/remote",
        "/api/v1/settings/background",
        "/api/v1/settings/browser",
        "/api/v1/settings/plugins",
        "/api/v1/settings/marketplaces",
    ]
    for path in route_paths:
        val = server.try_get(path)
        if val is not None:
            routes[path] = val

    works_view = routes.get("/api/v1/works") or {}
    work_ids = ["wright"] + [str(w["id"]) for w in works_view.get("works", []) if isinstance(w, dict) and w.get("id")]
    for wid in dict.fromkeys(work_ids):
        chk = server.try_get(f"/api/v1/works/{wid}/checks?project_id={project_id}")
        if chk is not None:
            routes[f"/api/v1/works/{wid}/checks"] = chk
        shared_file = server.try_get(f"/api/v1/works/{wid}/file")
        if shared_file is not None:
            routes[f"/api/v1/works/{wid}/file"] = shared_file

    blocks_view = routes.get("/api/v1/settings/blocks") or {}
    for blk in blocks_view.get("blocks", []):
        bid = str(blk.get("id") or "")
        if bid:
            prompt_view = server.try_get(f"/api/v1/settings/blocks/{bid}/prompt")
            if prompt_view is not None:
                routes[f"/api/v1/settings/blocks/{bid}/prompt"] = prompt_view
                routes[f"/api/v1/workspaces/{project_id}/settings/blocks/{bid}/prompt"] = prompt_view

    skills_view = server.get(f"/api/v1/workspaces/{project_id}/skills")
    for sk in skills_view.get("skills", []):
        sid = str(sk.get("id") or "")
        scope = str(sk.get("scope") or "builtin")
        if sid:
            sfile = server.try_get(f"/api/v1/workspaces/{project_id}/skills/{sid}?scope={scope}")
            if sfile is not None:
                routes[f"/api/v1/workspaces/{project_id}/skills/{sid}"] = sfile

    try:
        from importlib.metadata import version as _pkg_version

        current_ver = _pkg_version("wright")
    except Exception:
        current_ver = "0.1.0"
    release_view = server.try_get("/api/v1/settings/release") or {
        "current": current_ver,
        "latest": current_ver,
        "available": False,
        "url": "",
        "notes": "",
        "previous": "",
        "in_app": False,
    }

    return {
        "preferences": server.get("/api/v1/preferences"),
        "project": server.get("/api/v1/project"),
        "workspaces": server.get("/api/v1/workspaces"),
        "runtime_settings": server.get("/api/v1/settings"),
        "workspace_settings": server.get(f"/api/v1/workspaces/{project_id}/settings"),
        "permission_defaults": server.get(f"/api/v1/workspaces/{project_id}/settings/permissions"),
        "commands": server.get("/api/v1/commands"),
        "memory": server.get(f"/api/v1/workspaces/{project_id}/memory"),
        "memory_summary": server.get(f"/api/v1/workspaces/{project_id}/settings/memory/summary"),
        "skills": skills_view,
        "skill_switches": server.get(f"/api/v1/workspaces/{project_id}/settings/skills"),
        "schedules": server.get(f"/api/v1/workspaces/{project_id}/schedules"),
        "mcp": server.get(f"/api/v1/workspaces/{project_id}/settings/mcp"),
        "hooks": server.get("/api/v1/settings/hooks"),
        "project_hooks": server.get(f"/api/v1/workspaces/{project_id}/settings/hooks/project"),
        "hook_runs": server.get(f"/api/v1/workspaces/{project_id}/settings/hooks/runs"),
        "release": release_view,
        "usage": server.get("/api/v1/settings/usage"),
        "secrets": server.get("/api/v1/settings/secrets"),
        "git": server.get(f"/api/v1/workspaces/{project_id}/git"),
        "trees": trees,
        "files": files,
        "routes": routes,
    }


def _stamp_realistic_elapsed(
    events: list[dict[str, Any]], snapshot: dict[str, Any], total_ms: int
) -> None:
    """Stamp authentic captured model elapsed time so UI does not show `0s`."""
    if total_ms <= 0:
        return
    for ev in events:
        if ev.get("type") == "turn.completed" and isinstance(ev.get("payload"), dict):
            ev["payload"]["turn_elapsed_ms"] = total_ms
    for item in snapshot.get("timeline") or []:
        if isinstance(item, dict) and "turn_elapsed_ms" in item:
            item["turn_elapsed_ms"] = total_ms


def _capture_session_state(
    server: RecordedServer, session_id: str, project_id: str, touched_paths: list[str]
) -> dict[str, Any]:
    final_snapshot = server.get(f"/api/v1/sessions/{session_id}/snapshot")
    changes = server.get(f"/api/v1/sessions/{session_id}/changes?patches=true")
    review = server.get(f"/api/v1/sessions/{session_id}/review?scope=session&patches=true")
    git_status = server.get(f"/api/v1/sessions/{session_id}/git")
    grants = server.get(f"/api/v1/sessions/{session_id}/grants")
    skills = server.get(f"/api/v1/sessions/{session_id}/skills")
    blocks = server.try_get(f"/api/v1/sessions/{session_id}/blocks")

    context_details: dict[str, Any] = {}
    breakdown = final_snapshot.get("context_breakdown") or {}
    for cat in breakdown.get("categories", []):
        cat_id = str(cat.get("id") or "")
        if cat_id:
            detail = server.try_get(f"/api/v1/sessions/{session_id}/context/detail?category={cat_id}")
            if detail is not None:
                context_details[cat_id] = detail

    context_request = server.try_get(f"/api/v1/sessions/{session_id}/context/request")

    # Turn ordinals in Wright's timeline API are 0-indexed!
    turn_requests: dict[str, list[str]] = {}
    recorded_requests: dict[str, Any] = {}
    reqs_0 = server.try_get(f"/api/v1/sessions/{session_id}/turns/0/requests")
    if isinstance(reqs_0, dict):
        req_ids = list(reqs_0.get("requests", []))
        turn_requests["0"] = req_ids
        for req_id in req_ids:
            rec = server.try_get(f"/api/v1/sessions/{session_id}/requests/{req_id}")
            if rec is not None:
                recorded_requests[req_id] = rec

    # Capture subagent timelines so clicking `@Review` / subagent cards opens the real conversation.
    subagent_timelines: dict[str, Any] = {}
    for group in (final_snapshot.get("subagents") or [], final_snapshot.get("agents") or []):
        for agent in group:
            task_id = str(agent.get("task_id") or "")
            if task_id and task_id not in subagent_timelines:
                tl = server.try_get(f"/api/v1/sessions/{session_id}/agents/{task_id}/timeline")
                if tl is not None:
                    subagent_timelines[task_id] = tl
                    for sub_req_id in tl.get("requests") or []:
                        if isinstance(sub_req_id, str) and sub_req_id not in recorded_requests:
                            rec = server.try_get(f"/api/v1/sessions/{session_id}/requests/{sub_req_id}")
                            if rec is not None:
                                recorded_requests[sub_req_id] = rec

    files: dict[str, Any] = {}
    for rel in touched_paths:
        fview = server.try_get(f"/api/v1/sessions/{session_id}/file?path={rel}")
        if fview is not None:
            files[rel] = fview

    memory = server.get(f"/api/v1/workspaces/{project_id}/memory")
    return {
        "final_snapshot": final_snapshot,
        "blocks": blocks,
        "changes": changes,
        "review": review,
        "git": git_status,
        "grants": grants,
        "skills": skills,
        "context_details": context_details,
        "context_request": context_request,
        "turn_requests": turn_requests,
        "recorded_requests": recorded_requests,
        "subagent_timelines": subagent_timelines,
        "files": files,
        "memory": memory,
    }


def _record_branch(
    workspace_root: Path,
    llm: ReplayLLMServer,
    *,
    locale: str,
    prompt: str,
    permission_mode: str,
    blocks: list[str] | None,
    dirty_fix: bool,
    main_turns: list[dict[str, Any]],
    sub_turns: list[dict[str, Any]],
    approval_choice: str | None,
    touched_paths: list[str],
    seed_email_in_selector: bool,
) -> dict[str, Any]:
    ws = workspace_root / "ledger"
    _prepare_workspace(locale, ws, dirty_fix=dirty_fix)
    server = RecordedServer(workspace_root, ws, locale, llm.port)
    server.start()
    try:
        project = server.get("/api/v1/project")
        project_id = str(project["project_id"])
        email_fact_id = _seed_defaults(server, project_id, locale)
        llm.load(
            main_turns,
            sub_turns,
            aux_selected_facts=[email_fact_id] if seed_email_in_selector else [],
        )

        req_body: dict[str, Any] = {
            "environment": "local",
            "execution_mode": "sandbox",
            "permission_mode": permission_mode,
            "model": INTERNAL_MODEL,
            "client_request_id": str(uuid.uuid4()),
        }
        if blocks is not None:
            req_body["blocks"] = blocks
        created = server.post("/api/v1/sessions", req_body)
        session_id = str(created["session"]["session_id"])
        stream_id = str(created["stream_id"])
        initial_blocks = server.try_get(f"/api/v1/sessions/{session_id}/blocks")
        ws_url = f"{server.ws_base}/api/v1/sessions/{session_id}/stream?stream_id={stream_id}&last_seq=0"

        pre_pause_events: list[dict[str, Any]] = []
        post_pause_events: list[dict[str, Any]] = []
        pause_request_id: str | None = None
        pause_panels: dict[str, Any] | None = None
        pause_blocks: dict[str, Any] | None = None

        with ws_connect(
            ws_url,
            additional_headers={"Cookie": server.cookie_header, "Origin": server.base_url},
            open_timeout=15,
            close_timeout=5,
        ) as sock:
            sock.send(
                json.dumps(
                    {
                        "type": "turn.submit",
                        "command_id": str(uuid.uuid4()),
                        "prompt": prompt,
                        "attachment_ids": [],
                        "document_ids": [],
                        "references": [],
                        "quotes": [],
                    }
                )
            )
            deadline = time.monotonic() + 60
            phase = "pre"
            while time.monotonic() < deadline:
                raw = sock.recv(timeout=20)
                frame = json.loads(raw)
                if "snapshot" in frame and frame.get("type") == "snapshot_required":
                    continue
                (pre_pause_events if phase == "pre" else post_pause_events).append(frame)

                ev_type = frame.get("type")
                if ev_type == "interaction.requested" and phase == "pre":
                    req_id = str(frame.get("payload", {}).get("request_id", ""))
                    pause_request_id = req_id
                    pause_panels = server.get(f"/api/v1/sessions/{session_id}/snapshot?transcript=false")
                    pause_blocks = server.try_get(f"/api/v1/sessions/{session_id}/blocks")
                    if approval_choice is None:
                        raise RuntimeError(f"unexpected approval request for {prompt!r}: {frame}")
                    sock.send(
                        json.dumps(
                            {
                                "type": "interaction.respond",
                                "command_id": str(uuid.uuid4()),
                                "request_id": req_id,
                                "answer": approval_choice,
                            }
                        )
                    )
                    phase = "post"
                elif ev_type == "interaction.requested" and phase == "post":
                    raise RuntimeError(f"unexpected second approval for {prompt!r}: {frame}")
                elif ev_type in ("turn.completed", "turn.failed", "turn.cancelled"):
                    drain_until = time.monotonic() + 2.0
                    while time.monotonic() < drain_until:
                        try:
                            tail = json.loads(sock.recv(timeout=0.35))
                        except TimeoutError:
                            break
                        if "snapshot" in tail and tail.get("type") == "snapshot_required":
                            continue
                        (pre_pause_events if phase == "pre" else post_pause_events).append(tail)
                        if (
                            tail.get("type") == "session.status_changed"
                            and tail.get("payload", {}).get("execution") == "idle"
                        ):
                            break
                    break
            else:
                raise RuntimeError(f"timed out recording {prompt!r}")

        state = _capture_session_state(server, session_id, project_id, touched_paths)
        captured_ms = sum(int(t.get("duration_ms") or 0) for t in main_turns) + sum(
            int(t.get("duration_ms") or 0) for t in sub_turns
        )
        _stamp_realistic_elapsed(pre_pause_events + post_pause_events, state["final_snapshot"], captured_ms)

        replacements = [
            (str(ws.resolve()), DISPLAY_WORKSPACE),
            (str(ws), DISPLAY_WORKSPACE),
            (str(server.fake_home.resolve()), DISPLAY_HOME),
            (str(server.fake_home), DISPLAY_HOME),
            (str(REPO_ROOT.resolve()), "/opt/wright"),
            (str(REPO_ROOT), "/opt/wright"),
            (INTERNAL_MODEL, DISPLAY_MODEL),
        ]
        return _sanitize(
            {
                "initial_snapshot": created,
                "initial_blocks": initial_blocks,
                "pre_pause_events": pre_pause_events,
                "pause_request_id": pause_request_id,
                "pause_panels": pause_panels,
                "pause_blocks": pause_blocks,
                "post_pause_events": post_pause_events,
                **state,
            },
            replacements,
        )
    finally:
        server.stop()


class SharedPool:
    """Deduplicates repeated large JSON subtrees across scenarios into `$ref` entries."""

    def __init__(self, min_bytes: int = 1200) -> None:
        self.min_bytes = min_bytes
        self.pool: dict[str, Any] = {}

    def intern(self, value: Any) -> Any:
        if value is None or not isinstance(value, (dict, list)):
            return value
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(encoded) < self.min_bytes:
            return value
        digest = "s_" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:12]
        if digest not in self.pool:
            self.pool[digest] = value
        return {"$ref": digest}


def _deduplicate_fixture(fixture: dict[str, Any]) -> dict[str, Any]:
    pool = SharedPool(min_bytes=600)

    def intern_items_list(value: Any) -> Any:
        if isinstance(value, list):
            return [pool.intern(el) for el in value]
        return value

    def compact_request_obj(obj: Any) -> Any:
        if not isinstance(obj, dict):
            return obj
        if isinstance(obj.get("items"), list):
            obj["items"] = intern_items_list(obj["items"])
        if isinstance(obj.get("tools"), list):
            obj["tools"] = pool.intern(obj["tools"])
        if isinstance(obj.get("request"), dict):
            req = obj["request"]
            if isinstance(req.get("messages"), list):
                req["messages"] = intern_items_list(req["messages"])
            if isinstance(req.get("tools"), list):
                req["tools"] = pool.intern(req["tools"])
        return pool.intern(obj)

    def compact_container(container: dict[str, Any]) -> None:
        if "grants" in container:
            container["grants"] = pool.intern(container["grants"])
        if "skills" in container:
            container["skills"] = pool.intern(container["skills"])
        if isinstance(container.get("blocks"), dict):
            container["blocks"] = pool.intern(container["blocks"])
        if isinstance(container.get("context_details"), dict):
            compacted_details: dict[str, Any] = {}
            for k, v in container["context_details"].items():
                if isinstance(v, dict) and isinstance(v.get("items"), list):
                    v["items"] = intern_items_list(v["items"])
                compacted_details[k] = pool.intern(v)
            container["context_details"] = compacted_details
        if isinstance(container.get("context_request"), dict):
            container["context_request"] = compact_request_obj(container["context_request"])
        if isinstance(container.get("recorded_requests"), dict):
            container["recorded_requests"] = {
                k: compact_request_obj(v) for k, v in container["recorded_requests"].items()
            }

    boot = fixture.get("bootstrap")
    if isinstance(boot, dict) and isinstance(boot.get("routes"), dict):
        boot["routes"] = {k: pool.intern(v) for k, v in boot["routes"].items()}

    for sess in fixture.get("initial_sessions", []):
        compact_container(sess)
    for sc in fixture.get("scenarios", []):
        if isinstance(sc.get("initial_blocks"), dict):
            sc["initial_blocks"] = pool.intern(sc["initial_blocks"])
        if isinstance(sc.get("pause_blocks"), dict):
            sc["pause_blocks"] = pool.intern(sc["pause_blocks"])
        for br in sc.get("branches", {}).values():
            compact_container(br)

    fixture["shared"] = pool.pool
    return fixture


def _assert_no_private_leaks(serialized: str) -> None:
    if "/Users/" in serialized:
        raise RuntimeError("privacy check failed: found '/Users/' in demo fixture")
    user = os.environ.get("USER") or ""
    if user and user not in {"runner", "root", "demo"}:
        # Allow the public domain `williamlao.com`, forbid bare host username paths.
        if re.search(rf"/{re.escape(user)}(?:/|\"|\\|\s)", serialized):
            raise RuntimeError(f"privacy check failed: found host user path '/{user}' in demo fixture")


def record_locale(locale: str, scripts: list[dict[str, Any]], out_path: Path) -> dict[str, Any]:
    llm = ReplayLLMServer()
    llm.start()
    try:
        with tempfile.TemporaryDirectory(prefix=f"wright-demo-{locale}-") as tmp:
            tmp_path = Path(tmp)

            boot_root = tmp_path / "bootstrap"
            boot_ws = boot_root / "ledger"
            _prepare_workspace(locale, boot_ws)
            boot_server = RecordedServer(boot_root, boot_ws, locale, llm.port)
            boot_server.start()
            try:
                project = boot_server.get("/api/v1/project")
                project_id = str(project["project_id"])
                _seed_defaults(boot_server, project_id, locale)
                bootstrap_raw = _capture_bootstrap(boot_server, project_id, locale)
                replacements = [
                    (str(boot_ws.resolve()), DISPLAY_WORKSPACE),
                    (str(boot_ws), DISPLAY_WORKSPACE),
                    (str(boot_server.fake_home.resolve()), DISPLAY_HOME),
                    (str(boot_server.fake_home), DISPLAY_HOME),
                    (str(REPO_ROOT.resolve()), "/opt/wright"),
                    (str(REPO_ROOT), "/opt/wright"),
                    (INTERNAL_MODEL, DISPLAY_MODEL),
                ]
                bootstrap = _sanitize(bootstrap_raw, replacements)
            finally:
                boot_server.stop()

            canonical_pid = str(bootstrap["project"]["project_id"])
            scenarios_out: list[dict[str, Any]] = []
            for spec in scripts:
                branches_out: dict[str, Any] = {}
                shared_initial: dict[str, Any] | None = None
                shared_initial_blocks: dict[str, Any] | None = None
                shared_pre: list[dict[str, Any]] = []
                shared_pause_id: str | None = None
                shared_pause_panels: dict[str, Any] | None = None
                shared_pause_blocks: dict[str, Any] | None = None

                for bname, bcfg in spec["branches"].items():
                    rec = _record_branch(
                        tmp_path / f"{spec['id']}-{bname}",
                        llm,
                        locale=locale,
                        prompt=spec["prompt"],
                        permission_mode=spec["permission_mode"],
                        blocks=spec.get("blocks"),
                        dirty_fix=bool(spec.get("dirty_fix")),
                        main_turns=bcfg["main_turns"],
                        sub_turns=bcfg.get("sub_turns") or [],
                        approval_choice=bcfg.get("approval_choice"),
                        touched_paths=spec.get("touched_paths") or [],
                        seed_email_in_selector=bool(spec.get("seed_email_in_selector")),
                    )
                    if shared_initial is None:
                        shared_initial = rec["initial_snapshot"]
                        shared_initial_blocks = rec["initial_blocks"]
                        shared_pre = rec["pre_pause_events"]
                        shared_pause_id = rec["pause_request_id"]
                        shared_pause_panels = rec["pause_panels"]
                        shared_pause_blocks = rec["pause_blocks"]
                    branches_out[bname] = {
                        "events": rec["post_pause_events"],
                        "final_snapshot": rec["final_snapshot"],
                        "blocks": rec["blocks"],
                        "changes": rec["changes"],
                        "review": rec["review"],
                        "git": rec["git"],
                        "grants": rec["grants"],
                        "skills": rec["skills"],
                        "context_details": rec["context_details"],
                        "context_request": rec["context_request"],
                        "turn_requests": rec["turn_requests"],
                        "recorded_requests": rec["recorded_requests"],
                        "subagent_timelines": rec["subagent_timelines"],
                        "files": rec["files"],
                        "memory": rec["memory"],
                    }

                for snap in (shared_initial, shared_pause_panels):
                    if isinstance(snap, dict) and isinstance(snap.get("session"), dict):
                        snap["session"]["project_id"] = canonical_pid
                for br in branches_out.values():
                    if isinstance(br["final_snapshot"], dict) and isinstance(br["final_snapshot"].get("session"), dict):
                        br["final_snapshot"]["session"]["project_id"] = canonical_pid

                scenarios_out.append(
                    {
                        "id": spec["id"],
                        "title": spec["title"],
                        "subtitle": spec["subtitle"],
                        "prompt": spec["prompt"],
                        "keywords": spec["keywords"],
                        "permission_mode": spec["permission_mode"],
                        "initial_snapshot": shared_initial,
                        "initial_blocks": shared_initial_blocks,
                        "pre_pause_events": shared_pre,
                        "pause_request_id": shared_pause_id,
                        "pause_panels": shared_pause_panels,
                        "pause_blocks": shared_pause_blocks,
                        "branches": branches_out,
                    }
                )
                allow_br = branches_out["allow"]
                req_cnt = len(allow_br["recorded_requests"])
                sub_cnt = len(allow_br["subagent_timelines"])
                print(
                    f"[recorded] {locale}/{spec['id']}: pre={len(shared_pre)}, pause={shared_pause_id is not None}, "
                    f"branches={list(branches_out)}, reqs={req_cnt}, subagents={sub_cnt}",
                    flush=True,
                )

            fix_bug = next(sc for sc in scenarios_out if sc["id"] == "fix_bug")
            fix_allow = fix_bug["branches"]["allow"]
            welcome_snap = json.loads(json.dumps(fix_allow["final_snapshot"]))
            welcome_snap["session"]["session_id"] = "demo-welcome"
            welcome_snap["session"]["user_goal"] = (
                "Fix balance precision bug (sample session)"
                if locale == "en"
                else "修复小账本余额精度 Bug（示例会话）"
            )
            welcome_snap["session"]["active"] = True
            welcome_snap["session"]["project_id"] = canonical_pid
            welcome_snap["stream_id"] = "stream-demo-welcome"

            fixture: dict[str, Any] = {
                "schema_version": 2,
                "locale": locale,
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "model": DISPLAY_MODEL,
                "project_id": canonical_pid,
                "bootstrap": bootstrap,
                "initial_sessions": [
                    {
                        "scenario_id": "fix_bug",
                        "session_id": "demo-welcome",
                        "snapshot": welcome_snap,
                        "blocks": fix_allow["blocks"],
                        "changes": fix_allow["changes"],
                        "review": fix_allow["review"],
                        "git": fix_allow["git"],
                        "grants": fix_allow["grants"],
                        "skills": fix_allow["skills"],
                        "context_details": fix_allow["context_details"],
                        "context_request": fix_allow["context_request"],
                        "turn_requests": fix_allow["turn_requests"],
                        "recorded_requests": fix_allow["recorded_requests"],
                        "subagent_timelines": fix_allow["subagent_timelines"],
                        "files": fix_allow["files"],
                    }
                ],
                "scenarios": scenarios_out,
            }
            fixture = _deduplicate_fixture(fixture)
            serialized = json.dumps(fixture, ensure_ascii=False, separators=(",", ":"))
            _assert_no_private_leaks(serialized)

            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(serialized, encoding="utf-8")
            print(f"[done] wrote {out_path} ({len(serialized) / 1024:.1f} KB)", flush=True)
            return fixture
    finally:
        llm.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Record deterministic bilingual Wright demo fixtures.")
    parser.add_argument("--scripts", type=Path, default=SCRIPTS_PATH)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--locales", nargs="+", default=["en", "zh-CN"])
    args = parser.parse_args()

    master = json.loads(args.scripts.read_text(encoding="utf-8"))
    locales_map = master.get("locales") or {}
    for locale in args.locales:
        if locale not in locales_map:
            raise RuntimeError(f"locale {locale!r} missing in {args.scripts}")
        record_locale(locale, locales_map[locale], args.out_dir / f"demo-fixture.{locale}.json")


if __name__ == "__main__":
    main()
