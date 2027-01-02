# Settings

Wright keeps non-secret runtime settings in typed JSON files. Secrets stay in
the environment or a `.env` file.

## Where settings come from

From lowest to highest precedence:

1. Built-in defaults.
2. User file: `~/.wright/settings.json` (under `WRIGHT_HOME`).
3. Project file: `{project}/.wright/settings.json`, project-safe keys only.
4. Environment variables, including those loaded from `~/.wright/.env` and the
   allowlisted keys of the `.env` in the project Wright was started for.
5. Command-line flags (`--model`, `--transport`, `--with-rag`) for that run.

A model chosen inside a session (`/model`) is stored with the session and wins
over the settings when that session is resumed; `--model` still wins over it.

Files are nested JSON objects:

```json
{
  "llm": { "model": "gpt-4.1", "models": ["gpt-4.1", "gpt-4.1-mini"] },
  "session": { "auto_title": false }
}
```

Settings are read when a session runtime is assembled, so edits apply to new
sessions.

## Keys

| Key | Type | Default | Env override | Project file |
|---|---|---|---|---|
| `llm.model` | string | empty | `OPENAI_MODEL` | yes |
| `llm.context_limit` | integer ≥ 0 | 0 (automatic: the window, at most 400000) | `OPENAI_CONTEXT_LIMIT` | yes |
| `llm.context_limits` | list of `model=tokens` | empty | `WRIGHT_CONTEXT_LIMITS` (comma-separated) | yes |
| `llm.memory_model` | string | empty (uses `llm.model`) | `OPENAI_MEMORY_MODEL` | yes |
| `llm.models` | list of strings | empty (presets of ready providers) | `WRIGHT_MODELS` (comma-separated) | no |
| `llm.review_model` | string | empty (small model of the session's provider) | `WRIGHT_REVIEW_MODEL` | no |
| `auto_mode.environment` | list of sentences | empty | `WRIGHT_AUTO_MODE_ENVIRONMENT` (comma-separated) | no |
| `auto_mode.allow` | list of sentences | empty | `WRIGHT_AUTO_MODE_ALLOW` (comma-separated) | no |
| `auto_mode.block` | list of sentences | empty | `WRIGHT_AUTO_MODE_BLOCK` (comma-separated) | no |
| `auto_mode.never` | list of sentences | empty | `WRIGHT_AUTO_MODE_NEVER` (comma-separated) | no |
| `auto_mode.timeout` | integer ≥ 5 (seconds) | 45 | `WRIGHT_AUTO_MODE_TIMEOUT` | no |
| `llm.prices` | list of `model=input/output[/cache_read]` | empty | `WRIGHT_MODEL_PRICES` (comma-separated) | no |
| `llm.model_list_refresh_hours` | integer ≥ 0 | 24 (0: only on Refresh) | `WRIGHT_MODEL_LIST_REFRESH_HOURS` | no |
| `session.auto_title` | boolean | true | `WRIGHT_AUTO_TITLE` | no |
| `skills.disabled` | list of skill ids | empty | `WRIGHT_DISABLED_SKILLS` (comma-separated) | yes |
| `memory.enabled` | boolean | true | `WRIGHT_MEMORY_ENABLED` | no |
| `memory.recall` | boolean | true | `WRIGHT_MEMORY_RECALL` | no |
| `memory.auto_extract` | boolean | true | `WRIGHT_MEMORY_AUTO_EXTRACT` | no |
| `memory.embedding_model` | `provider/model` | empty (recall by words only) | `WRIGHT_MEMORY_EMBEDDING_MODEL` | no |
| `logging.level` (what reaches the terminal; the full-screen TUI writes only to `~/.wright/logs/wright.log`, and the CLI shows log lines only when a level is set) | `DEBUG` … `CRITICAL` | `WARNING` | `WRIGHT_LOG_LEVEL` | no |
| `logging.request_days` | integer ≥ 0 | 14 (0: record no requests) | `WRIGHT_REQUEST_LOG_DAYS` | no |
| `keys.storage` | `keychain` \| `file` | `keychain` (the file where the system has none) | `WRIGHT_KEY_STORAGE` | no |
| `images.model` | `provider/model`, `cli/codex` or `cli/agy` | empty (no images) | `WRIGHT_IMAGE_MODEL` | no |
| `images.quality` | `auto` \| `low` \| `medium` \| `high` | `auto` | `WRIGHT_IMAGE_QUALITY` | no |
| `voice.model` | `provider/model` | empty (no spoken input) | `WRIGHT_VOICE_MODEL` | no |
| `updates.check` | boolean | true | `WRIGHT_UPDATE_CHECK` | no |
| `knowledge.enabled` | boolean | false | `WRIGHT_KNOWLEDGE_ENABLED` | no |
| `knowledge.paths` | list of paths in the project | `docs`, `README.md` | `WRIGHT_KNOWLEDGE_PATHS` | yes |
| `knowledge.embedding_model` | `provider/model` | empty (keyword search only) | `WRIGHT_KNOWLEDGE_EMBEDDING_MODEL` | no |
| `knowledge.rerank_model` | `provider/model` | empty (keep the merged ranking) | `WRIGHT_KNOWLEDGE_RERANK_MODEL` | no |
| `tools.web_search` | `auto` \| `openai` \| `tavily` \| `brave` \| `off` | `auto` (first provider with a key, else `openai`: OpenAI's search through the ChatGPT sign-in) | `WRIGHT_SEARCH_PROVIDER` | no |
| `tools.check_edits` | boolean | true | `WRIGHT_CHECK_EDITS` | no |
| `tools.blocks` | list of sets and block ids | `all` | `WRIGHT_BLOCKS` | yes |
| `tools.block_sets` | list of `name: block block` | empty | `WRIGHT_BLOCK_SETS` | no |
| `tools.block_layout` (where the console shows each block of the default) | list of `column/block` or `column/name: block block` | four columns with three groups | `WRIGHT_BLOCK_LAYOUT` | no |
| `mcp.trust_project` | boolean | false | `WRIGHT_TRUST_PROJECT_MCP` | no |
| `sandbox.default_execution` | `sandbox` \| `host` | `sandbox` | `WRIGHT_DEFAULT_EXECUTION` | no |
| `sandbox.egress` | `proxy` \| `legacy` | `proxy` | `WRIGHT_SANDBOX_EGRESS` | no |
| `sandbox.network_policy` | `deny\|ask\|allow` | `ask` | `WRIGHT_SANDBOX_NETWORK_POLICY` | no |
| `sandbox.package_registries` | bool | `true` | `WRIGHT_SANDBOX_PACKAGE_REGISTRIES` | no |
| `sandbox.local_servers` | bool | `true` | `WRIGHT_SANDBOX_LOCAL_SERVERS` | no |
| `sandbox.shared_tmp` | bool | `true` | `WRIGHT_SANDBOX_SHARED_TMP` | no |
| `sandbox.cache_limit_gb` | integer | `10` | `WRIGHT_SANDBOX_CACHE_LIMIT_GB` | no |
| `hooks.config` | path | empty (no hooks) | `WRIGHT_HOOKS_CONFIG` | no |
| `hooks.trust_project` | boolean | false | `WRIGHT_TRUST_PROJECT_HOOKS` | no |

The schema lives in `domain/model/settings.py` (`SETTING_SPECS`); this table
follows it. `skills.disabled` drops those skills from the catalog the model
sees and makes `load_skill` refuse them; it is read on every request, so the
Context panel's switches take effect on the next one. A body loaded before the
switch stays in the conversation. The `memory.*` switches are described in [memory.md](memory.md#配置); a
project file cannot set them, so a cloned repository cannot turn memory back
on. `mcp.trust_project`, `sandbox.*` and `hooks.*` are about trust and
code execution, so only the user file or the environment may set them; see
[permissions.md](permissions.md). `--trust-project-mcp`, `--execution-mode` and
`--hooks-config` still win for one run. An empty environment variable counts as unset. Booleans in the
environment accept `1/true/yes/on` and `0/false/no/off`.

Web preferences in `settings.json` use the `ui` section. The user layer holds
`send_key`, `restore_session`, `notifications`, `approval_sound`, `accent`,
`text_font`, `message_size`, `mono_font`, `code_size`, `code_wrap`, `terminal_dock`, `file_editor`, `reduce_motion`
and `shortcuts`. `file_editor` picks the code editor that Web opens files in; `auto` takes the one in
`$VISUAL` or `$EDITOR` when it has a window, or else the first one installed.
`text_font` and `mono_font` are `inter` or `jetbrains` (both come with Wright), `system`, or the name of a font. The page
asks `GET /settings/fonts` for the families on the computer Wright runs on, and offers those the browser can draw.
A font that is missing falls back to the default. Safari hides fonts that a person installed, so it offers fewer.
See `.env.example` for their environment overrides. `ui.terminal_notifications`
(`auto`, `bell` or `off`) is for the CLI and TUI: how they call you when a turn ends or waits
for you while the terminal is not in view. User-only
`session.reply_language` selects automatic, English or Simplified Chinese. `session.keep_running` lets
unfinished work, the web console and schedules go on after their terminal is closed (macOS and Linux).
`remote.enabled` and `remote.relay` (`WRIGHT_REMOTE_ENABLED`, `WRIGHT_REMOTE_RELAY`, user-only) let paired
phones reach the web console; see [phone-access.md](phone-access.md).

`llm.output_limit` sets a per-request output ceiling (zero uses the provider
default). `llm.monthly_budget` enables a user-wide monthly list-price ceiling
in whole USD (zero disables it). `llm.budget_alert` displays the 80 percent
threshold. The ledger covers new requests and uses Wright's list-price
estimates. When the cap is active, a request pauses if Wright cannot establish
its maximum cost. This currently includes the Anthropic Messages transport,
whose cache write prices are outside the available bound.

`llm.idle_timeout` is how many seconds a model connection may stay silent
(300 by default). It is not a limit on the whole reply: any data, a keep-alive
included, starts it again.

Model role settings `llm.fast_model`, `llm.plan_model` and `llm.fallback_model` are
optional named models. Use `llm.disabled_models` for provider-qualified
exclusions. `llm.reasoning_effort` applies to every model that takes a level
(see [Reasoning effort](models-and-providers.md#reasoning-effort)); a model without the chosen level uses the next lower one it has. A conversation can choose its own effort (`/effort`, or the Web model menu), which is
saved in the session and wins over the setting.
`llm.auto_compact` turns automatic compaction on or off; `llm.compact_strategy`
picks how it works and `llm.compact_threshold` (a share of the context window) says
when it starts.

- `fold` (default): past the threshold, the oldest tool results are folded down to
  two thirds of it (in a small window, where instructions and tools take most of that,
  to half of what the conversation has below the threshold), and that set stays until the folded request crosses the
  threshold again. Only a request still above 90% of the window, or above the
  threshold if that is higher, gets a summary.
- `summary`: past the threshold, the conversation is summarized and later
  requests start from the summary.

With automatic compaction on, going on after a pause of more than three hours also leaves
large old tool results out, whatever the strategy: by then the provider's cache of the
conversation is gone (see [native-tool-calling.md](native-tool-calling.md)).

`llm.compact_model` names the model that writes summaries, for automatic
compaction and for `/compact [instructions]`; empty uses the session's model. A
summary that fails leaves the conversation as it was.
The user's messages, loaded skills and the names of changed files and running work are
kept next to the summary word for word, up to fixed sizes (see
[native-tool-calling.md](native-tool-calling.md)).

With automatic compaction on, a request the provider refuses as too long is shortened
and sent again, at most twice. If the refusal names the limit, Wright uses that figure
until another model is selected. With it off, the turn fails and says so.

`llm.review_model` and `auto_mode.*` steer the reviewer of the `auto` permission
mode (see [permissions.md](permissions.md#自动审查模式auto)). They are read again for every review, so
a change counts at once. All of them are user-only: a repository must not choose
who reviews its commands or what is let through. A damaged `auto_mode.block` or
`auto_mode.never` is an error instead of an empty list.
`tools.blocks` chooses what an agent is put together from (see [blocks.md](blocks.md)). A project file may
set it. Reading, editing and commands come along unless the list has `bare`. The setting adds and removes tools, but loosens no permission and turns on neither memory nor knowledge.
`tools.disabled` excludes named built-ins from new sessions and their subagents, `tools.shell_timeout`
caps command lifetime, and `tools.shell_output` sets how many bytes of a command's output one result
shows the model (8,000 by default). Subagents and scheduled runs keep to both. The setting does not
change what is stored, so `shell_output` still finds lines in the rest.

The About section supports selected configuration categories. Bundles exclude
credential files and MCP credential values; Hooks bundles carry the file
reference. Project values can be imported only into their source project.
Import and reset preview the affected files and changed key names before
applying a revision.

## Models and providers

Providers (built-in and the user's own in `~/.wright/providers.json`), their
keys, Sign in with ChatGPT, model names, fetched model lists and the pickers
are described in [models-and-providers.md](models-and-providers.md). In
short: set a provider's key and its models work; add any OpenAI- or
Anthropic-compatible endpoint as a provider of its own; name a model bare
(`gpt-5`) or as `provider/model`.

**Context window.** `llm.context_limit` says how much of a model's window a
conversation may fill, up to the window itself. At 0 that is automatic: the
whole window, but at most 400000 tokens (`AUTO_CONTEXT_LIMIT`), because long
conversations cost more on every request and models find less in them. Where
the window is unknown, the setting is used as it is, or 128000 without one.

`llm.context_limits`, entries `model=tokens`, corrects the window of single
models. It is used as it is, whatever `llm.context_limit` says.

Where a provider publishes an input limit below the context window, the
catalog uses the input limit. A malformed `llm.context_limits` entry is
skipped with a warning.

**Model picker.** `llm.models` replaces the picker's list. When it is empty
the picker offers the presets of every ready provider, and models listed by a
ready provider without presets.

## Model prices

The web console shows an estimated cost for each session. Wright ships list
prices for common models from Anthropic, OpenAI, Google, DeepSeek, Zhipu and
Qwen (`domain/model/llm/pricing.py`, with the date they were checked and the
pages they came from). A gateway prefix such as `openai/` and a dated snapshot
suffix such as `-2025-08-07` still find the family's price.

`llm.prices` adds a model the list lacks or replaces a list price. Each entry
is `model=input/output[/cache_read]` in USD per million tokens; without a
cache price, cached tokens are billed as input:

```json
{"llm": {"prices": ["kimi-k3=3/15/0.3", "my-gateway-model=0.5/2"]}}
```

Cache writes cost 1.25x input on Claude models (the five-minute cache) and
input elsewhere. The estimate leaves out batch and priority tiers and most
long-context surcharges. While any request in a session used a model with no
known price, the session cost shows as unknown rather than a partial sum. A
malformed entry is skipped with a warning. Prices are user-only: a cloned
repository should not decide what a session appears to cost.

## What a project file may set

A project file can arrive with a cloned repository, so it may only choose the
model: `llm.model`, `llm.context_limit`, `llm.context_limits` and
`llm.memory_model`, the same non-secret keys a project `.env` may set. Endpoints, paths Wright
imports code from, logging and every other key are user-only. Wright ignores
them in a project file and logs a warning naming the file and key.

## Validation

- Unknown keys and invalid values are ignored with a warning; the lower layer
  stands.
- Keys that look like credentials (`api_key`, `token`, `secret`, `password`)
  are rejected in any file. Put secrets in the environment or `.env`.
- An unreadable user file, or an invalid `hooks.config` in the user file,
  stops startup instead
  of falling back. A fallback could load code from somewhere else or drop the
  hooks that deny tool calls. An unreadable `~/.wright/providers.json` stops
  new sessions the same way. An
  unreadable project file is only a warning.
- `sandbox.default_execution` and `sandbox.egress` fall back to their default
  on an invalid value, because the default (`sandbox`, `proxy`) is the
  stricter choice.

## Not in settings

These stay environment-only:

- `WRIGHT_HOME`, `WRIGHT_MEMORY_DIR` and `WRIGHT_PERMISSION_CONFIG`, which
  locate state, including the settings file itself, and
  `WRIGHT_PERMISSION_INTERACTIVE`, a process switch for tests and scripts. The
  web console shows their values under Advanced.
- Interface preferences (language, theme, how thinking is shown, whether finished turns fold their work) in `~/.wright/preferences.json`.

API keys are not settings either. They live in the system keychain, `~/.wright/.env` or the
environment and are never written to a settings file. The web console can
set and remove the keys it knows (see below).

## API keys

The keys Wright knows are `OPENAI_API_KEY` and the provider keys of the model
catalog (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`,
`ZAI_API_KEY`, `DASHSCOPE_API_KEY`), `TAVILY_API_KEY`, `BRAVE_API_KEY` and
`SILICONFLOW_API_KEY`. For each the console reports only where it comes from:

- `keychain`: in the system keychain; `unreadable` when it did not open;
- `file`: set in `~/.wright/.env`;
- `env`: set outside both (the shell or a project `.env`), which wins at
  startup, so the console leaves it alone;
- `missing`.

`UserSecretStore` writes to the keychain and falls back to the file when there
is none, it refuses, or the value reads back differently. macOS is reached
through `/usr/bin/security`, with the value on its input: an entry belongs to
the program that made it, so one made by Python would ask the person again after
every update of Python. Windows and Linux use the `keyring` library, and only its
backends of the system. `~/.wright/keychain.json` lists the names of the keys in
the keychain. Without that list the keychain is never opened, so nobody is asked
to unlock it for nothing, and its version tells other processes to read again.
Entries are named after the Wright home, so two homes do not share keys. A key
in both places counts as the file has it. `POST /api/v1/settings/secrets/move`
(`{"to": "keychain" | "file"}`) copies each key, reads it back and only then
removes the old copy; `failed` names the ones that stayed.

Writing a key to the file replaces its line in `~/.wright/.env`, keeps every other line,
writes the file atomically with mode 0600, and updates the running process,
so the next session uses it without a restart. Values are one line of
printable text without quotes or backslashes. No response ever contains a
value.

## Editing settings

**Web console:** Settings has nine pages in three groups, and a search across
all of them: General and Appearance; Models, Permissions, Memory and
Knowledge base; Usage, Advanced and About. Pages that hold several kinds
of things have tabs. `PAGE_GROUPS` and `PAGES` in `entries.tsx` say what is where.
What the agent can use is on a page of its own, Tools in the sidebar, with the
tabs Built-in, MCP, Skills and Plugins (`panels/tools/ToolsPage.tsx`); a search
in the settings leads there too. Which rows the sidebar has is kept as
`sidebar_rows` in the preferences.
Changes are saved as they are made; only presets are saved by hand
([works.md](works.md)).

- Each row edits the user file. For a project-safe key, the row's menu offers
  "Set for this project only", which switches that row to the project file;
  "Use the value for all projects" removes the project value. A row says
  which file is in effect when it edits the other one.
- A key set by an environment variable is locked, with a lock icon on the
  row and one summary at the top of the page listing every such key.
- Models lists every provider: whether it is ready, its endpoint, its key,
  the models it last listed with a Refresh button, and a menu to change the
  endpoint, switch it off or remove it. OpenAI also offers Continue with
  ChatGPT. Saving a key fetches that provider's models. Add provider takes a
  template or any compatible endpoint. When the effective `llm.model` or
  `llm.memory_model` cannot be routed, the row shows the error a new session
  would stop with. A model's price and context limit are edited with the model,
  under its provider (`llm.prices`, `llm.context_limits`).
- Permissions edits the default permission mode, where commands run,
  sandbox networking and project MCP trust, and lists the stored rules; see
  [permissions.md](permissions.md#在设置页修改默认值). Loosening values ask first.
- The Tools page edits the search provider and its keys, the MCP servers in
  `~/.wright/mcp.json` and the project's `.wright/mcp.json`, and the skill
  switches (`skills.disabled`): for all projects, or from a skill's menu for this one.
- Advanced has the hooks file. The page lists its hooks
  and their recent runs, checks the file and opens it in the editor, but never
  writes it; see [lifecycle-hooks-and-traces.md](lifecycle-hooks-and-traces.md#在设置页查看).
- API key fields are write-only: set, replace or remove.
- Advanced lists the configuration files with a read-only view (API key
  values masked), a button that opens the file in the desktop's editor, and
  copy path. The page does not save these files; the rows above do.

**CLI and TUI:**

```
/settings                                 list what differs from the defaults, with its source
/settings all                             list every key
/settings set [--project] KEY VALUE       write to the user (or project) file
/settings unset [--project] KEY           remove the key from that file
```

Values are parsed like environment variables: `true/false`, numbers, and
comma-separated lists.

**HTTP API:** `GET /api/v1/workspaces/{id}/settings` describes every key for
that project: effective value, source layer (`default`, `user`, `project`,
`env`), the raw value in each file, whether an environment variable
overrides it, and which files may hold it. Its `models` field describes
providers and models (see
[models-and-providers.md](models-and-providers.md#http-api)) and `chatgpt`
whether a ChatGPT plan is connected, never tokens. `PUT` with `{"scope": "user" |
"project", "key": "llm.model", "value": ...}` writes one key, and
`"value": null` removes it. `/api/v1/settings` does the same with no project
(user file only). Writes follow the same rules as loading: a project-scope
write of a user-only key, a secret or an invalid value is refused with 400.
The same response lists the environment-only variables under `environment`.

The Settings page also uses these routes, each under `/api/v1` (user layer
only) and `/api/v1/workspaces/{id}` (with that project):

| Route | Does |
|---|---|
| `GET /settings/permissions` | default mode, the user and project rules, built-in rules marked `locked` |
| `PUT /settings/permissions/mode` | `{"mode": ...}` sets the default mode in the user permission file |
| `POST /settings/permissions/rules` | `{"effect": "deny" \| "ask", "scope", "text"}` adds a rule |
| `DELETE /settings/permissions/rules/{scope}/{id}` | removes a rule; built-in rules are refused |
| `GET /settings/skills`, `PUT /settings/skills/{id}` | skill switches without a session |
| `GET /settings/mcp`, `PUT /settings/mcp/{name}`, `PUT /settings/mcp/{scope}/{name}/enabled`, `PUT /settings/mcp/{name}/trust`, `DELETE /settings/mcp/{scope}/{name}` | MCP servers; `env` and `headers` values are write-only, a `null` value keeps the stored one, and `enabled: false` skips the server when new sessions start |
| `GET /settings/mcp-registry?search=` | the public registry of MCP servers, asked by the server and only for a search that was typed. Its answer is untrusted: names, versions and addresses must have the expected form, addresses must be `https://`, and a server whose start is not fully understood is left out. |
| `PUT /settings/mcp/{name}` with `secret` | names among `env` and `headers` whose values are kept with the API keys as `WRIGHT_MCP_<SERVER>_<FIELD>`; the file refers to them. They are removed once no entry refers to them. |
| `GET /settings/usage` | monthly cost, input/output tokens, session count and average duration, 14-day daily totals, previous-month comparison, and month-end pace forecast |
| `GET /settings/knowledge/status` | the sources of the project and those of all projects, each with its state and the files left out; how far indexing is; whether search is hybrid |
| `POST /settings/knowledge/index` | bring both indexes up to date in the background, or build them again (`rebuild`); may call the embedding API |
| `POST /settings/knowledge/sources` | add a path, or fetch a web page (`url`; again to refresh it), for the `project` or `everywhere` |
| `POST /settings/knowledge/sources/remove` | take a source off; deletes only copies that Wright made |
| `POST /settings/knowledge/files` | store one uploaded file (multipart: `where`, `name`, `file`); indexing starts with the next `index` |
| `POST /settings/knowledge/search` | a trial search (`query`, `top_k` 1–10) returning the hits, the mode and any fallback note |
| `GET /settings/memory/summary` | read-only counts of active/quarantined facts and episodes, plus the memory storage directory |
| `GET /settings/files/{key}` | one of Wright's configuration files, read-only and at most 256 KB; `key` is `settings`, `permissions`, `keys`, `mcp`, or with a project `project_settings`, `project_permissions`, `project_mcp`. The `.env` behind `keys` comes back with every value masked |
| `GET /settings/hooks/runs` | the last 30 hook runs in this project, read from the end of its newest traces, with secrets masked; empty without a project |
| `POST /settings/files/{key}/open` | opens that file in the desktop's default text editor (`open -t`, `xdg-open`, the Windows file association), or its nearest folder when the file does not exist yet. Only these names are accepted, never a path |

User-only routes: `GET /api/v1/settings/secrets`, `PUT` or `DELETE
/api/v1/settings/secrets/{name}` (`{"value": ...}`), `GET
/api/v1/settings/hooks`, which parses the hooks file in effect (`--hooks-config`,
else `hooks.config`), `POST /api/v1/settings/hooks/open`, which opens that file in
the desktop's text editor and takes no path,
`POST /api/v1/settings/chatgpt/login` (opens the system browser; the
callback is `GET /auth/callback` on this process), and `DELETE
/api/v1/settings/chatgpt`. Those ChatGPT routes never return tokens.

## Adding a key

1. Add a `SettingSpec` to `SETTING_SPECS` and a field to the matching section
   dataclass in `domain/model/settings.py`; an import-time check keeps the two
   in step.
2. Keep it user-only unless it can only choose among harmless options. Mark
   endpoints and code-loading paths `fail_closed`.
3. Read it from `WrightSettings` where the runtime is assembled and pass the
   value in. Don't read the environment variable directly.
4. Update the table above and `.env.example`.

## Code layout

| Layer | Module | Owns |
|---|---|---|
| domain | `model/settings.py` | schema, defaults, value coercion |
| domain | `policy/settings.py` | layer merge, project allowlist, secret rejection |
| domain | `gateway/settings.py` | `SettingsStore` protocol |
| infrastructure | `config/settings_store.py` | JSON files, locked atomic writes |
| application | `settings/service.py` | resolve, describe, validated update |
| application | `settings/models.py` | provider key status and catalog models for the editor |
| application | `composition/settings.py` | binds the stores; `load_settings(project_root)`, `sandbox_egress()` |
| domain | `gateway/secrets.py`, `gateway/mcp_config.py` | `SecretStore`, `McpConfigStore` protocols |
| infrastructure | `config/secret_store.py`, `config/keychain.py`, `config/mcp_config_store.py` | the keychain, `~/.wright/.env` and `mcp.json` edits |
| application | `settings/secrets.py` | which keys may be written, and where each one comes from |
| application | `permission/defaults.py` | default mode and stored rules, without a session |
| application | `workspace/mcp_config.py` | MCP servers as configured, values hidden |
| interfaces | `web/settings_routes.py` | the HTTP routes above |
