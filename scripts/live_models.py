"""Run Wright end to end against real models and print a pass table.

Not part of pytest: it costs money and needs network. Each run assembles a
real runtime in a throwaway workspace and state directory, sends one or two
prompts and checks the answer, the tool calls and the files.

    SILICONFLOW_API_KEY=... uv run python scripts/live_models.py
    uv run python scripts/live_models.py --models zai-org/GLM-5.3 --protocols messages --runs 1

The key is read from the environment, or from ``~/.wright/.env`` when unset.
SiliconFlow serves both OpenAI chat and Anthropic Messages, so one key covers
both transports.
"""

# The state directory must be set before Wright is imported.
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "https://api.siliconflow.cn/v1"
KEY_ENV = "SILICONFLOW_API_KEY"
DEFAULT_MODELS = (
    "deepseek-ai/DeepSeek-V4-Flash",
    "zai-org/GLM-5.3",
    "Pro/moonshotai/Kimi-K2.6",
    "Qwen/Qwen3.6-35B-A3B",
)
PROTOCOLS = ("chat", "messages")


@dataclass
class Outcome:
    ok: bool
    reason: str = ""
    tools: list[str] = field(default_factory=list)
    seconds: float = 0.0
    prompt_tokens: int = 0
    cache_read_tokens: int = 0


@dataclass(frozen=True)
class Scenario:
    name: str
    prompts: tuple[str, ...]
    files: dict[str, str]
    check: Callable[[str, list[str], Path], str]


def _need(*words: str) -> Callable[[str], str]:
    def check(answer: str) -> str:
        missing = [word for word in words if word.lower() not in answer.lower()]
        return f"answer lacks {missing}" if missing else ""
    return check


def _check_plain(answer: str, tools: list[str], _ws: Path) -> str:
    if tools:
        return f"called tools {tools}"
    return _need("PONG")(answer)


def _check_read(answer: str, tools: list[str], _ws: Path) -> str:
    return _need("AMBER-42")(answer) or ("" if tools else "answered without reading")


def _check_parallel(answer: str, tools: list[str], _ws: Path) -> str:
    return _need("1187", "5521")(answer)


def _check_deferred(answer: str, tools: list[str], _ws: Path) -> str:
    if "vault_lookup" not in " ".join(tools):
        return f"never called vault_lookup (calls: {tools})"
    return _need("VAULT-dihcro")(answer)


def _check_write(answer: str, tools: list[str], ws: Path) -> str:
    target = ws / "hello.py"
    if not target.is_file():
        return "hello.py was not created"
    return "" if "hi from wright" in target.read_text(encoding="utf-8") else "hello.py lacks the text"


def _check_recall(answer: str, tools: list[str], _ws: Path) -> str:
    return _need("7319")(answer)


SCENARIOS = (
    Scenario("plain", ("Reply with the single word PONG and nothing else. Do not use any tools.",), {}, _check_plain),
    Scenario(
        "read", ("What is the secret word in notes.txt? Answer with the word only.",),
        {"notes.txt": "Shopping: eggs, milk.\nsecret word: AMBER-42\n"}, _check_read,
    ),
    Scenario(
        "parallel", ("Read a.txt and b.txt and report both codes.",),
        {"a.txt": "code: 1187\n", "b.txt": "code: 5521\n"}, _check_parallel,
    ),
    Scenario(
        "deferred", ("Use the vault_lookup tool to look up the key 'orchid' and tell me the exact value it returns.",),
        {}, _check_deferred,
    ),
    Scenario(
        "write", ("Create a file hello.py that prints exactly: hi from wright",),
        {}, _check_write,
    ),
    Scenario(
        "recall",
        ("Remember the number 7319 for later. Reply with OK only.",
         "What number did I ask you to remember? Reply with the number only."),
        {}, _check_recall,
    ),
)


def _key() -> str:
    value = os.environ.get(KEY_ENV, "").strip()
    if value:
        return value
    env_file = Path.home() / ".wright" / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            name, _, raw = line.partition("=")
            if name.strip() == KEY_ENV:
                return raw.strip().strip("'\"")
    return ""


def _prepare_home(home: Path, protocol: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    provider = {"name": "SiliconFlow", "base_url": BASE_URL, "key_env": KEY_ENV, "protocol": protocol}
    (home / "providers.json").write_text(json.dumps({"providers": {"siliconflow": provider}}), encoding="utf-8")
    server = {"command": sys.executable, "args": [str(ROOT / "scripts" / "live_mcp_server.py")]}
    (home / "mcp.json").write_text(json.dumps({"mcpServers": {"vault": server}}), encoding="utf-8")


class _Approve:
    """Allow every request once: the workspace is a throwaway directory."""

    def prompt_permission(self, permission_prompt) -> str:
        ids = [choice.id for choice in permission_prompt.choices]
        return "allow_once" if "allow_once" in ids else next((item for item in ids if item.startswith("allow")), "deny")

    def prompt_user(self, question: str, context: str = "", options: tuple[str, ...] = ()) -> None:
        del question, context, options
        return None


def _tool_names(messages) -> list[str]:
    names: list[str] = []
    for message in messages:
        for call in message.get("tool_calls") or ():
            function = call.get("function") or {}
            name = function.get("name") or call.get("name") or ""
            if name == "call_tool":
                try:
                    inner = json.loads(function.get("arguments") or "{}")
                except json.JSONDecodeError:
                    inner = {}
                name = f"call_tool:{inner.get('name', '?')}"
            names.append(name)
    return names


def _final_text(messages) -> str:
    for message in reversed(messages):
        if message.get("role") == "assistant" and isinstance(message.get("content"), str) and message["content"].strip():
            return message["content"]
    return ""


def _run_one(model: str, scenario: Scenario, max_steps: int) -> Outcome:
    from wright.application.composition.runtime import (
        RuntimeConfig,
        assemble_runtime,
        shutdown_runtime,
    )

    with tempfile.TemporaryDirectory(prefix="wright-live-") as raw:
        workspace = Path(raw)
        for name, text in scenario.files.items():
            (workspace / name).write_text(text, encoding="utf-8")
        started = time.monotonic()
        runtime = assemble_runtime(
            RuntimeConfig(workspace=workspace, model=f"siliconflow/{model}", no_session_persistence=True),
            prompter=_Approve(), start_automation=False,
        )
        try:
            answer = ""
            for prompt in scenario.prompts:
                answer = runtime.agent.run(prompt, max_steps=max_steps) or ""
                if runtime.agent.last_error:
                    raise RuntimeError(runtime.agent.last_error)
            messages = runtime.session_state.messages
            answer = answer or _final_text(messages)
            tools = _tool_names(messages)
            usage = runtime.session_state.total_usage
            reason = scenario.check(answer, tools, workspace)
            return Outcome(
                not reason, reason, tools, time.monotonic() - started,
                usage.prompt_tokens, usage.cache_read_tokens,
            )
        finally:
            shutdown_runtime(runtime)


def _child(args: argparse.Namespace) -> None:
    """Run every model and scenario for one protocol; print one JSON line each."""
    chosen = [item for item in SCENARIOS if not args.scenarios or item.name in args.scenarios]
    for model in args.models:
        for scenario in chosen:
            for run in range(args.runs):
                try:
                    outcome = _run_one(model, scenario, args.max_steps)
                except Exception as exc:
                    outcome = Outcome(False, f"{type(exc).__name__}: {str(exc)[:300]}")
                row = {"model": model, "scenario": scenario.name, "run": run, **vars(outcome)}
                print("RESULT " + json.dumps(row, ensure_ascii=False), flush=True)


def _report(rows: list[dict]) -> None:
    scenarios = [item.name for item in SCENARIOS if any(row["scenario"] == item.name for row in rows)]
    keys = sorted({(row["protocol"], row["model"]) for row in rows})
    print("\n| protocol | model | " + " | ".join(scenarios) + " | cache read |")
    print("|---" * (len(scenarios) + 3) + "|")
    for protocol, model in keys:
        cells = []
        mine = [row for row in rows if row["protocol"] == protocol and row["model"] == model]
        for name in scenarios:
            runs = [row for row in mine if row["scenario"] == name]
            cells.append(f"{sum(row['ok'] for row in runs)}/{len(runs)}")
        prompt = sum(row["prompt_tokens"] for row in mine)
        cached = sum(row["cache_read_tokens"] for row in mine)
        share = f"{cached * 100 // prompt}%" if prompt else "-"
        print(f"| {protocol} | {model} | " + " | ".join(cells) + f" | {share} |")
    failures = [row for row in rows if not row["ok"]]
    if failures:
        print("\nFailures:")
        for row in failures:
            print(f"- {row['protocol']} {row['model']} {row['scenario']}#{row['run']}: {row['reason']}"
                  f" (calls: {row['tools']})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", type=lambda raw: raw.split(","), default=list(DEFAULT_MODELS))
    parser.add_argument("--protocols", type=lambda raw: raw.split(","), default=list(PROTOCOLS))
    parser.add_argument("--scenarios", type=lambda raw: raw.split(","), default=[])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--max-steps", type=int, default=12)
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        _child(args)
        return
    key = _key()
    if not key:
        raise SystemExit(f"Set {KEY_ENV} (or put it in ~/.wright/.env) to run live tests")
    rows: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="wright-live-home-") as raw:
        for protocol in args.protocols:
            home = Path(raw) / protocol
            _prepare_home(home, protocol)
            # Approvals go to _Approve instead of failing closed for want of a terminal.
            env = {**os.environ, KEY_ENV: key, "WRIGHT_HOME": str(home), "WRIGHT_PERMISSION_INTERACTIVE": "1"}
            command = [sys.executable, __file__, "--child", "--runs", str(args.runs),
                       "--max-steps", str(args.max_steps), "--models", ",".join(args.models)]
            if args.scenarios:
                command += ["--scenarios", ",".join(args.scenarios)]
            print(f"== {protocol}", flush=True)
            process = subprocess.Popen(command, env=env, cwd=home, stdout=subprocess.PIPE, text=True)
            assert process.stdout is not None
            for line in process.stdout:
                if not line.startswith("RESULT "):
                    continue
                row = {"protocol": protocol, **json.loads(line[len("RESULT "):])}
                rows.append(row)
                mark = "ok " if row["ok"] else "FAIL"
                print(f"  {mark} {row['model']} {row['scenario']}#{row['run']} {row['seconds']:.0f}s {row['reason']}",
                      flush=True)
            process.wait()
    _report(rows)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "src"))
    main()
