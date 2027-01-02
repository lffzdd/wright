# Models and providers

How Wright decides where a model's requests go, which key they carry, which
API they speak, and which models a picker offers.

## Pieces

| Piece | Where | What it holds |
|---|---|---|
| Provider | `domain/model/llm/providers.py` | id, name, endpoint, key variable, protocol, on/off, optional sign-in |
| Provider file | `~/.wright/providers.json` | the user's changes to built-in providers and their own providers |
| Keys | the system keychain, `~/.wright/.env` or the environment ([settings](settings.md#api-keys)) | one variable per provider; never in the provider file |
| ChatGPT sign-in | `~/.wright/chatgpt/` | tokens of Sign in with ChatGPT (mode 0600) |
| Model table | `domain/model/llm/catalog.py` | offline fallback context windows, capabilities and picker presets |
| Model lists | `~/.wright/cache/models/<id>.json` | what each provider's `/models` returned when last fetched |
| Live metadata | `~/.wright/cache/models-metadata.json` | cached public catalog (`models.dev`, ETag-revalidated) for prices, limits, capabilities and release dates |
| Router | `ModelRouter` in `catalog.py` | model name → provider, endpoint, key, protocol, context window |
| Directory | `application/models/directory.py` | the one place settings, pickers and sessions ask |

## Providers

Six providers are built in: OpenAI, Anthropic, Google, DeepSeek, Zhipu and
Alibaba Qwen. They are always present. A user can switch one off, or give it
an endpoint; Qwen needs one because its endpoint contains the account's
workspace id.

A user can add any OpenAI- or Anthropic-compatible endpoint as a provider.
The Settings page offers templates for OpenRouter, Moonshot, SiliconFlow and
Ollama, and a form for anything else.

```json
{
  "providers": {
    "qwen": {"base_url": "https://ws1.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"},
    "deepseek": {"enabled": false},
    "gateway": {"name": "Company gateway", "base_url": "https://llm.example.com/v1",
                "key_env": "GATEWAY_API_KEY", "protocol": "chat",
                "model_protocols": {"anthropic/claude-x": "messages"}},
    "ollama": {"name": "Ollama", "base_url": "http://localhost:11434/v1", "key_env": ""}
  }
}
```

Rules, all checked when the file is read:

- Only the user's file holds providers. A project cannot add one, because a
  provider decides where a key is sent.
- An unreadable file stops new sessions with an error rather than guessing
  without it. The Settings page shows the error and the built-in providers.
- A built-in provider takes only `base_url` and `enabled`.
- `base_url` is http(s) and carries no credentials.
- Each provider has its own key variable. A custom provider's defaults to
  `<ID>_API_KEY`; it must end in `_API_KEY`, so the key editor cannot be used
  to set `PATH` or `WRIGHT_HOME`. Two providers cannot share one, and only
  OpenAI uses `OPENAI_API_KEY`. An empty `key_env` means the endpoint takes
  no key.
- `protocol` is `auto`, `chat`, `responses` or `messages`. `auto` picks
  `responses` for `api.openai.com`, `messages` for `api.anthropic.com` and
  `chat` for everything else.
- `model_protocols` (custom providers only) maps a model name, as sent to the
  API and ignoring case, to `chat`, `responses` or `messages`, for a gateway
  whose models do not all speak one API. Everything else follows `protocol`.

## Credentials

A provider is ready when it is on, has an endpoint, and has a credential:

1. its key variable is set; or
2. it is OpenAI and the user signed in with ChatGPT with plan usage on; or
3. it takes no key.

A key wins over the sign-in. A sign-in is a `SignIn` (`domain/gateway/credentials.py`)
matched by the provider's `sign_in` id; it may fix the protocol and its token
is fetched again before each request. Credential kinds are `api_key`, `none`
or a sign-in id, so adding another sign-in needs no change to the router.
The ChatGPT sign-in (`ChatGPTSignIn`) only ever unlocks OpenAI, always speaks
`responses`, and is refreshed when the stored token is near expiry. A sign-in that can no longer be refreshed
fails the request with a message asking to sign in again. The client id that ChatGPT
issued for this host outlives signing out (`client.json`): registering the same host again is
refused with `invalid_grant`. After such a refusal the next attempt uses the id that was just
issued. A kept id is tried once, in case ChatGPT no longer knows it.

Requests to OpenAI's own API (an API key or the ChatGPT sign-in) carry the
session id as `prompt_cache_key` and as the `session_id` header; a subagent
has its own session id. OpenAI keeps prompt caches per machine and ChatGPT
routes a request by that header, so without it almost every request lands on
a cold machine and pays for its whole history again. Other hosts that speak
`responses` get neither, since they may reject fields they do not know.

A caller that is not chat, such as the knowledge embedder, asks
`ModelDirectory.api_key(provider_id)`. It returns only that provider's own key
(or nothing for a keyless provider) and refuses a sign-in, which stands in for
chat only. A key in the environment is not enough: the provider has to be in
the registry, so the user decides where the key goes.

Settings → Models lets you add a model ID under its provider when the provider
does not list it. These IDs are stored in the provider's `manual_models` in
`providers.json`, survive list refreshes, and appear in the default picker
when the provider is ready. The `llm.models` override still takes precedence.

## Naming a model

- Bare, `gpt-5`: the model table names its provider. A name the table does
  not know is looked up in the fetched model lists; one provider serving it
  is enough, several is an error that lists the `provider/model` choices.
- Qualified, `openrouter/anthropic/claude-x`: the part before the first `/`
  names a configured provider, and the rest is sent to the API as is. Any
  model the provider serves works, listed or not.

A session stores what was picked. The API only ever sees the name without
the provider prefix.

The reviewer of the `auto` permission mode uses `llm.review_model`. Without one it
uses `ModelRouter.small_model` of the provider the session is on (the table
`_SMALL_MODELS` in `catalog.py`), so the conversation goes to no new company and a
ChatGPT sign-in is enough. A provider without an entry, or whose fetched list lacks
the model, is reviewed by the session's own model, which is also tried when the
small one fails. `composition/auto_review.py` makes both clients as copies of the
session's client: usage ledger, prices and the monthly budget apply to them.

## Model lists

A list is fetched:

- on the Refresh button, after saving a provider's key on the Settings page,
  after a ChatGPT sign-in or `wright --chatgpt-login`;
- when a provider is added, given a new endpoint or switched on, if it is
  ready then (Ollama needs no key, so it is listed at once);
- in the background, at most one run per process, for every ready provider
  whose list is missing or older than `llm.model_list_refresh_hours`
  (default 24; 0 turns this off). Opening the Settings page, a model picker
  or a new session starts it; what it fetches shows on the next look.

Building a view never waits on the network.
A failed fetch keeps the previous list and shows the error on the provider.
`model_kind` sorts what a provider lists into chat, embedding, rerank, image,
transcription and speech; each picker shows its own kind, and moderation models
are left out. SiliconFlow is asked for each kind, since its names do not tell.
`manual_models` are sorted by name too; one that cannot be placed counts as chat.

In the web console every setting that takes a model uses `ModelRolePicker`, whatever
the kind; `kindModels.tsx` holds which settings take which kind. The Models tab
of the Models section lists all of them, and the Knowledge and Memory sections show
their own as a card with a switch and that picker (`FeatureModel.tsx`): off is no model. A provider's list offers the same choice from the
model's side (`UseFor.tsx`).

Once a provider has a fetched model list, Settings and pickers show only the
models that provider actually returned (plus any `manual_models`), sorted newest
first by release date (or semantic version when undated) and flagship tier. The
built-in model table only acts as an offline fallback before a list is fetched.

Active refreshes and stale background refreshes also revalidate the public
`models.dev` metadata catalog (sending no API keys and using HTTP `ETag` /
`304 Not Modified`), caching compact pricing, context windows, capabilities and
release dates in `~/.wright/cache/models-metadata.json`. Failures are logged
and keep the previous cache or built-in fallback.

## Images

`images.model` names the model behind the `generate_image` tool; without one the
model does not see the tool. `image_dialect` picks the request format from the
endpoint's host: Google, Alibaba and SiliconFlow have their own, everything else
is asked in OpenAI's. Settings show the quality only where `image_qualities`
says it changes something. A size the provider refuses is replaced once by the
nearest one its error names, if the shape is close; a picture is never stretched.

ChatGPT sign-in in Wright does not authorize image API calls. The two reserved image
references `cli/codex` and `cli/agy` use the installed CLI's own login in a fresh
local runtime. They declare external and network access and never select an API key
on failure. The CLI receives only staged references and the image request. Codex
returns image bytes on the matching App Server turn. Antigravity reports tool errors
inside the event stream even on a successful turn. Only one valid image in the
identified conversation directory is accepted. CLI usage is recorded as plan usage.

## Voice

`voice.model` names the model that writes down recordings, for the page (`POST /api/v1/voice`)
and for the terminals (`interfaces/dictation.py`). `speech_api.py` sends them as 16 kHz mono WAV
of up to five minutes, in the request format of the endpoint's host.

`domain/model/voice.py` collects the names a project is likely to need. Models that take hints
get them; SiliconFlow ignores hints, so `respell` also joins what came back as separate words
("use reducer") when the letters are exactly those of a known name. It never guesses.

A terminal does not say when a key is let go. `TalkKey` takes fast repeats for a held key and a
single later press for the end.

Recordings are not stored. The requests are not in the usage ledger: providers do not report
what they cost, and a request of unknown cost would hold up a monthly budget.

## Reasoning effort

The levels are `none`, `minimal`, `low`, `medium`, `high`, `xhigh` and `max`; each model
takes some of them. `ModelRouter.efforts` finds which: from the provider's own list (ChatGPT's,
DeepSeek's and OpenRouter's have them), then that provider's table in `models.dev`, then, for a
gateway neither knows, by name: OpenAI's reasoning models get low, medium and high, others
none. A model whose thinking can only be switched on and off has no levels.

`default` sends nothing, so the model uses its own level. That level is known from the
provider's list (ChatGPT, DeepSeek and OpenRouter say it) and else from its documentation
(`default_efforts.py`); otherwise it is shown as unknown, never guessed or taken from another
provider, whose default can differ for the same model. The message box names the level in use,
also when it is the default; for a conversation that is only shown, as after a restart, the page
takes the levels from the model list.

A chosen level stays with the conversation when its model changes. A model without it works at
the next lower level it has, or its lowest (`nearest_effort`). It goes out as
`reasoning_effort` (chat), `reasoning.effort` (responses) or `output_config.effort` (messages).

## Context windows and pricing

A model's context window (what Settings shows) comes from, in order:
`llm.context_limits` for that model, the window the serving provider reported in its model list for the active credential, the
cached `models.dev` metadata catalog, then the built-in model table. A session fills it up to
`llm.context_limit`, or up to 400000 tokens when that is 0; see
[settings.md](settings.md). A
provider reports one in a list row's `context_length`, `context_window`,
`max_context_length`, `max_input_tokens`, `inputTokenLimit` or
`top_provider.context_length`; most report none. Google's OpenAI-compatible
list has none, so for Google the lister also reads `inputTokenLimit` from its
own `/v1beta/models`. Reported windows are cached with the list and refreshed
with it.

Whether a model sees images (`ModelRoute.sees_images`) comes from the serving
provider's list, then that provider's own table in the `models.dev` catalog,
then the built-in table. A model of the same name at another provider says
nothing, so the answer can be unknown. A model known to take text only gets a
line of text where each picture was (`domain/model/llm/images.py`); the history
keeps the picture for a later model. When the answer is unknown the pictures
are sent, and if the provider refuses them because the model has no image
input, the request goes out once more without them and the client remembers.

Pictures go out through `infrastructure/storage/images.py`: upright, at most
2576 pixels on the long side and 3.75 MB. Claude refuses a request with more
than 20 images when one has a side above 3000, so a single large screenshot
could otherwise block a long session for good. The stored original keeps its
size.

Pricing follows the same precedence: `llm.prices`, then prices reported by the
serving provider (such as OpenRouter), then cached `models.dev` metadata, then
the built-in fallback price table.
A sign-in (the ChatGPT plan) is not billed per request: its requests cost
$0, so they never count against `llm.monthly_budget`, and the Context panel
shows their cost as "No charge".

Each request's usage keeps its cache reads, cache writes and reasoning tokens
next to input and output. The user-wide ledger (`~/.wright/model-usage.sqlite3`)
also records the model, provider and how it is billed (`plan` for a sign-in,
`key` for an API key, `free` with no credential), so Settings → Usage breaks the
month down by model, with each one's cache share. Requests recorded before
these columns existed are listed under no model. The turn footer, subagent
cards and request history show the cache share too; the footer and Settings
mark it amber when a large input over several requests was under 30% cached,
which usually means the start of the prompt changed between requests.

## Pickers

Every picker (the Settings page's role assignment, the Web composer, TUI
`/model`) offers the same list, `ModelDirectory.choices()`:

1. `llm.models`, when set, replaces everything else;
2. for a ready provider with a fetched model list: its usable presets plus up to
   3 newer tool-capable models ahead of them (or up to 30 live models when no
   built-in presets are present) and its `manual_models`;
3. for a ready provider without a fetched list yet: its built-in presets (if
   any) and `manual_models`.

Either way a model is offered only when it can be used now: it routes to a
provider, that provider is ready and has not refused its credential, and the
model is not disabled. The Settings view returns this list as `role_choices`;
the composer reads it from there and refetches when Settings changes.

The current model is not added to the list. A picker shows it on its own and,
when it is no longer offered, marks it unavailable instead of offering it.
A saved role stays assigned when its model leaves the list.

Sessions ask on every look and read the settings as they are then, so a key
added, a sign-in finished or a model enabled while a session is open shows
up without restarting it. Every request also takes the credential that is set at
that moment, so a replaced key works in sessions that are already open. In a
terminal, `/connect` replaces it.

## Protocol of a session

A session speaks its provider's protocol. `--transport` overrides it for one
run, and a scheduled task's `transport` for that run; ChatGPT sign-in
refuses anything but `responses`. A resumed conversation whose history holds
Responses state stays on `responses`, and switching such a conversation to a
model on a Chat endpoint is refused.

## When a request fails

`infrastructure/llm/attempts.py` is the only place that retries, for all three
protocols; the SDKs' own retries are off. Each attempt runs on its own thread,
so stopping works while the model is silent and while Wright waits to try
again. A turn that is stopped leaves that thread to end with the next piece of
data or at the idle timeout.

| What happened | What Wright does |
|---|---|
| Connection, HTTP 408, 409, 429, 5xx, or the same errors inside a stream, before any output | up to 5 attempts, 1, 2, 4 and 8 seconds apart plus a little, or as long as `Retry-After` asks (up to 120 seconds) |
| OpenAI or the ChatGPT sign-in does not confirm the first attempt (`response.created`) within 45 seconds; it normally takes 1 to 3 | asked again, then with the full `llm.idle_timeout` |
| Silence for `llm.idle_timeout`, or an answer that is no model reply | one more attempt |
| Used-up quota, refused key, bad certificate, any other 4xx, a longer `Retry-After` | fails at once |
| The connection breaks after output started | the part is kept and the agent loop asks again, up to 3 unusable replies in a row |
| The reply hits the output limit | the model is told to be shorter or to work in smaller steps, same limit of 3 |
| The model or a content filter refuses | the turn ends |

Every retry shows a notice with the cause and the wait. Tools run only from a
complete reply, so no retry can run one twice. With `llm.monthly_budget` set, a
request gets one attempt, because its cost is reserved once. The final error
has a stable `error.*` code (`domain/model/llm/model_errors.py`), which every
interface turns into its own language with the next step.

## HTTP API

Under `/api/v1`, user layer only:

| Route | Does |
|---|---|
| `GET /settings` (and the workspace variant) | `models`: providers with status, credential kind, whether the key is set and the last fetch; every known model with its `ref`, context window and price; templates; routing problems of `llm.model` and `llm.memory_model` |
| `POST /settings/providers` | add one: `{"template": "openrouter"}` or `{"name", "base_url", "protocol", "needs_key"}`; one that is ready at once is listed |
| `PUT /settings/providers/{id}` | change `name`, `base_url`, `protocol`, `model_protocols`, `manual_models` or `enabled`; a new endpoint or switching it on lists its models again |
| `DELETE /settings/providers/{id}` | remove a custom provider; a built-in one returns to its defaults |
| `POST /settings/providers/{id}/models` | fetch its model list now |
| `POST /settings/chatgpt/login`, `DELETE /settings/chatgpt` | sign in and out of ChatGPT |

No response ever includes a key or a token.
