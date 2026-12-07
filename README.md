# Wright

A coding agent for the terminal. Point it at a workspace, give it a task, and it
uses files, shell, web, MCP tools, skills, and sub-agents to get the work done.

Wright uses native function calling through the OpenAI-compatible Chat Completions
API. The model returns tool calls or a normal text answer; Wright runs the tools
and returns each result with its original call ID. Permissions, concurrent tools,
checkpoints, memory, and autonomy remain in the runtime.

The original custom JSON ReAct implementation is preserved at the
`legacy-json-react` Git tag. See [the migration and study guide](docs/native-tool-calling.md)
for the reading order, execution records, and how to open the old version.

## Install

```bash
git clone git@github.com:lffzdd/wright.git
cd wright
uv sync
```

Put your API key in `~/.wright/.env` (or the real environment):

```bash
OPENAI_API_KEY=sk-...
```

Put the model, which must support native function calling, in
`~/.wright/settings.json`:

```json
{
  "llm": { "model": "gpt-6.2-sol" }
}
```

OpenAI, Anthropic, Google, DeepSeek, Zhipu and Qwen are built-in providers:
set a provider's key (`ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, …) and the
model picker offers its current models. OpenAI also works with a ChatGPT plan
(`wright --chatgpt-login`). Any other OpenAI- or Anthropic-compatible endpoint
(OpenRouter, Ollama, a company gateway) can be added as a provider in
Settings → Models, with its own key; its models are fetched from the endpoint.
See [docs/models-and-providers.md](docs/models-and-providers.md).

A project's `.wright/settings.json` may only choose the model
(`llm.model`, `llm.context_limit`, `llm.context_limits`, `llm.memory_model`); a project `.env` only
supplies API keys and those model names. Wright ignores anything else there,
because a cloned repository or a sandboxed command can write those files.
Environment variables such as `OPENAI_MODEL` still work and override both
files. See [docs/settings.md](docs/settings.md) for every key.

### Web search

`web_search` is offered to the model only when a search provider key is set;
`web_fetch` and `http_request` are always available. Supported providers are
Tavily (`TAVILY_API_KEY`) and Brave Search (`BRAVE_API_KEY`). With several keys,
set `WRIGHT_SEARCH_PROVIDER=tavily|brave` in `~/.wright/.env`; otherwise the
first configured one wins. `TAVILY_BASE_URL` / `BRAVE_BASE_URL` point at a proxy
and, like every endpoint setting, are ignored in a project `.env`.

## Run

From the repo root:

```bash
uv run wright
```

or:

```bash
uv run python -m wright.main
```

That starts the localhost-only Web console and opens a browser. Use `--ui tui`
for the terminal UI, `--ui cli` for the text REPL, or `--ui headless` for the
automation host.

The agent edits the current directory (or `--workspace DIR`). Sessions, traces,
and the task database go to `~/.wright/projects/<id>/`, not into your repo.
Resume with `wright --continue` or `wright --resume`. Native sessions use checkpoint
version 2; version 1 sessions must be opened with `legacy-json-react`. Start a new
session after upgrading; existing checkpoint files are not converted or deleted.

The TUI also offers `/new`, `/resume`, and `/model`. `/new` and `/resume` rebuild
the session runtime cleanly; `/model` switches the active OpenAI-compatible model
for subsequent requests. Configure optional model choices with `llm.models`.

```bash
cd /path/to/your/project
uv run --directory /path/to/wright wright
# or, after `uv tool install`:
wright
wright --workspace /path/to/your/project
```

### Local Web console

`wright` starts the Web console by default:

```bash
wright --workspace /path/to/your/project
wright --web-port 8765 --web-capacity 4 --no-open
```

Wright binds only to `127.0.0.1`. At startup it creates a one-time bootstrap
token in the URL fragment, exchanges it for an HttpOnly SameSite cookie, and
removes the fragment in the browser.

After changing the Web frontend, run `npm ci` and `npm run build` from `web/`.
Vite writes the production bundle into `src/wright/interfaces/web/static`, the
same directory served by `wright`. The normal `/` entry renders the
reference-inspired workspace with real session data; no visual fixture mode is
required or shipped.

For Git projects, new Web sessions use independent worktrees by default under
`~/.wright/worktrees/<project-id>/<session-id>` on branches named
`wright/<session-id>`. They start from the current checkout's `HEAD`; uncommitted
checkout changes are not copied. Choose **Current checkout** explicitly to use
those existing changes. Only one local-checkout session can be active at once.
Non-Git projects use that local mode automatically.

Closing a session saves its checkpoint and stops its runtime while retaining
the execution directory. Archiving removes a worktree only when it is clean and
has no commits after its recorded base; otherwise Wright retains the branch and
path for manual review. The Changes inspector is read-only and Git-only.

### Job scheduling and recovery

`wright --ui headless --workspace <project>` explicitly starts the local
ApplicationHost for persisted job definitions; it does not install a service or
leave a background process behind. Closing a chat session does not cancel an
already accepted durable run, while stopping the host stops new scheduling and
waits for workers before closing MCP connections and SQLite.

Interactive command IDs are stored with their payload and state. Accepted but
not started input is re-queued after a restart; a command interrupted while it
was running is recorded as `unknown` and is not automatically replayed. This
prevents duplicate side effects but is not an exactly-once guarantee for shell,
MCP, or other external work.

Pending permission and ask-user requests are also recorded with their Run
scope. The current protocol deliberately fails them closed on process restart:
the old in-memory waiter no longer exists, so a late reply cannot restart a
tool call. A future resumable interaction transport must create a new explicit
request rather than reuse a historic approval.

Delivered MCP images are copied to managed project artifacts instead of being
kept as base64 in history/checkpoints. The authenticated Web endpoint is
`/api/v1/sessions/<session>/artifacts/<artifact>`; it serves only references
recorded by that session's tool history. PNG/JPEG/WebP content is decoded and
validated against the declared MIME type using the same limits as uploaded
attachments. Invalid images are reported explicitly and are not registered.
Chat and Responses requests resolve image references only at the provider
boundary, after the corresponding batch of tool results. Missing or damaged
artifacts produce an explicit unavailable-image note; base64 never enters the
checkpoint. Context estimates reserve an image budget for these references.

Web sessions sharing an execution directory reuse one ApplicationHost while
retaining separate job definitions. Their schedulers share a single dispatch
slot. A tool whose result cannot be committed makes its durable Run `unknown`;
that Run is never automatically retried, even with a retry policy. Whole-run
retries are limited to failures before any tool executed.

Durable Runs keep an independent SQLite history (`durable_run_history`) with
ordered user input, model-step, tool-intent/result, child-agent, and completion
facts. This history remains queryable after the source chat session closes and
is exposed to authenticated Web clients at `/api/v1/runs/<run-id>`. It is not a
checkpoint and contains no live threads, processes, or unredacted credentials.

## Interface language

The application interface language is an app-wide preference, not a project or
session setting. It covers buttons, menus, settings, help, status, and permission
prompts in the Web console, TUI, and CLI. It does not control the assistant's
reply language. Replies follow the user's language, and internal instructions
sent to the model stay in English.

The preference is stored in `~/.wright/preferences.json` as `interface_language`.
Supported values are `en` (English, the default) and `zh-CN` (简体中文). An
invalid value falls back to English.

- CLI: `wright --interface-language zh-CN` saves the preference and uses it for
  that process. A later start reads the saved value. `--help` uses the saved
  language. A running CLI does not switch language in place.
- TUI: `/language` shows the current language. `/language en` or
  `/language zh-CN` updates the current screen and saves the preference without
  rebuilding the agent, clearing the session, or stopping a running task.
- Web: the Interface language control in the top bar applies immediately and
  saves the same preference. The open session and any running task stay in place.

## Tests

```bash
uv run pytest -q
uv run python scripts/smoke_agent.py
uv run python scripts/smoke_subagent.py
```

Browser end-to-end tests drive the real web console in headless Chromium against
a scripted OpenAI-compatible model (`tests/e2e_web/fake_llm.py`), including
provider quirks such as HTTP errors, slow streams and non-standard tool-call
fragments. They are opt-in:

```bash
uv sync --group e2e
uv run playwright install chromium
WRIGHT_E2E_WEB=1 uv run pytest tests/e2e_web
```

Knowledge search is off unless `knowledge.enabled` is true. When on, Wright
indexes the files and folders in `knowledge.paths` (default `docs` and
`README.md`) into a local SQLite index and offers `knowledge_search`, a
keyword search over them. Nothing extra to install.

## Layout

| Path | Role |
|------|------|
| cwd / `--workspace` | Project files the agent may edit |
| `~/.wright/projects/<id>/` | Sessions, traces, shared task DB |
| `~/.wright/worktrees/<id>/<session-id>/` | Isolated Web-session worktrees |
| `~/.wright/memory/` | Long-term memory |
| `~/.wright/mcp.json` | User MCP servers |
| `{project}/.wright/mcp.json` | Project MCP servers (override user on the same name) |
| `{project}/.wright/skills/` | Project skills (override user skills) |
| `~/.wright/skills/` | User skills |
| `src/wright/` | Agent runtime |
| `web/` | React + TypeScript Web console source |
| `src/wright/interfaces/web/static/` | Prebuilt Web assets included in the Python package |
| `tests/` | pytest suite |
| `examples/` | Sample skills and an `mcp.json` template |
| `docs/` | Design notes |

Copy `examples/skills/` into `~/.wright/skills` or a project’s `.wright/skills`.
The root agent discloses the current catalog and loads a body with `load_skill`.
See `docs/skills-and-knowledge.md`.
Copy `examples/mcp.json` to `~/.wright/mcp.json` or `{project}/.wright/mcp.json`
when you actually want MCP servers — Wright does not seed a dummy config.

## License

MIT
