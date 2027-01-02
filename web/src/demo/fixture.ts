import type { Locale } from "../i18n";
import type { SessionSummary, Snapshot, UiEvent } from "../types";
import contract from "../ui-event-contract.json";

export interface DemoBranch {
  events: UiEvent[];
  final_snapshot: Snapshot;
  blocks?: Record<string, unknown> | null;
  changes: Record<string, unknown>;
  review: Record<string, unknown>;
  git: Record<string, unknown>;
  grants: Record<string, unknown>;
  skills: Record<string, unknown>;
  context_details: Record<string, unknown>;
  context_request: Record<string, unknown> | null;
  turn_requests: Record<string, string[]>;
  recorded_requests: Record<string, unknown>;
  subagent_timelines?: Record<string, unknown>;
  files: Record<string, { path: string; content: string; binary: boolean; line_count?: number }>;
  memory: Record<string, unknown>;
}

export interface DemoScenario {
  id: string;
  title: string;
  subtitle: string;
  prompt: string;
  keywords: string[];
  permission_mode: string;
  initial_snapshot: Snapshot;
  initial_blocks?: Record<string, unknown> | null;
  pre_pause_events: UiEvent[];
  pause_request_id: string | null;
  pause_panels: Record<string, unknown> | null;
  pause_blocks?: Record<string, unknown> | null;
  branches: { allow: DemoBranch; deny?: DemoBranch };
}

export interface DemoInitialSession {
  scenario_id: string;
  session_id: string;
  snapshot: Snapshot;
  blocks?: Record<string, unknown> | null;
  changes: Record<string, unknown>;
  review: Record<string, unknown>;
  git: Record<string, unknown>;
  grants: Record<string, unknown>;
  skills: Record<string, unknown>;
  context_details: Record<string, unknown>;
  context_request: Record<string, unknown> | null;
  turn_requests: Record<string, string[]>;
  recorded_requests: Record<string, unknown>;
  subagent_timelines?: Record<string, unknown>;
  files: Record<string, { path: string; content: string; binary: boolean; line_count?: number }>;
}

export interface DemoBootstrap {
  preferences: Record<string, unknown>;
  project: Record<string, unknown>;
  workspaces: {
    selected_project_id: string | null;
    projects: Array<{ project_id: string; name: string; root: string; selected?: boolean; exists?: boolean }>;
  };
  runtime_settings: Record<string, unknown>;
  workspace_settings: Record<string, unknown>;
  permission_defaults: Record<string, unknown>;
  commands: Array<{ name: string; description: string; usage: string }>;
  memory: Record<string, unknown>;
  memory_summary: Record<string, unknown>;
  skills: Record<string, unknown>;
  skill_switches: Record<string, unknown>;
  schedules: Array<Record<string, unknown>>;
  mcp: Record<string, unknown>;
  hooks: Record<string, unknown>;
  project_hooks: Record<string, unknown>;
  hook_runs: Record<string, unknown>;
  release: Record<string, unknown>;
  usage: Record<string, unknown>;
  secrets: Record<string, unknown>;
  git: Record<string, unknown>;
  trees: Record<string, { path: string; entries: Array<Record<string, unknown>> }>;
  files: Record<string, { path: string; content: string; binary: boolean; line_count?: number }>;
  routes?: Record<string, unknown>;
}

export interface DemoFixture {
  schema_version: number;
  locale: Locale;
  recorded_at: string;
  model: string;
  project_id: string;
  bootstrap: DemoBootstrap;
  initial_sessions: DemoInitialSession[];
  scenarios: DemoScenario[];
  shared?: Record<string, unknown>;
}

export function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

/** Recursively resolves `{ "$ref": "s_..." }` entries against the fixture's shared pool. */
export function resolveShared<T>(value: T, shared?: Record<string, unknown>): T {
  if (!shared || value === null || typeof value !== "object") return clone(value);
  const expand = (node: unknown): unknown => {
    if (node === null || typeof node !== "object") return node;
    if (Array.isArray(node)) return node.map(expand);
    const obj = node as Record<string, unknown>;
    const keys = Object.keys(obj);
    if (keys.length === 1 && keys[0] === "$ref" && typeof obj.$ref === "string" && obj.$ref in shared) {
      return expand(shared[obj.$ref]);
    }
    const out: Record<string, unknown> = {};
    for (const k of keys) out[k] = expand(obj[k]);
    return out;
  };
  return clone(expand(value) as T);
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

export function matchScenario(prompt: string, scenarios: DemoScenario[]): DemoScenario | null {
  const clean = prompt.trim().toLowerCase();
  if (!clean) return null;
  for (const sc of scenarios) {
    if (sc.prompt.trim().toLowerCase() === clean) return sc;
  }
  for (const sc of scenarios) {
    if (sc.keywords.some((kw) => clean.includes(kw.toLowerCase()))) return sc;
  }
  return null;
}

export interface RewriteIds {
  sessionId: string;
  streamId: string;
  seq: number;
  commandId?: string;
  requestId?: string;
}

/** Rewrites session/stream/sequence metadata on a recorded event so parseEvent accepts it. */
export function rewriteEvent(raw: UiEvent, ids: RewriteIds): UiEvent {
  const payload = clone(raw.payload) as Record<string, unknown>;
  if ("session_id" in payload) payload.session_id = ids.sessionId;
  if (ids.commandId && "command_id" in payload) payload.command_id = ids.commandId;
  if (ids.requestId && "request_id" in payload) payload.request_id = ids.requestId;
  return {
    ...raw,
    event_id: `${ids.sessionId}:evt:${ids.seq}`,
    session_id: ids.sessionId,
    stream_id: ids.streamId,
    seq: ids.seq,
    emitted_at: new Date().toISOString(),
    payload,
  };
}

/** Synthesizes a valid protocol turn when the visitor sends free text outside the 4 scenarios. */
export function fallbackEvents(params: {
  sessionId: string;
  streamId: string;
  startSeq: number;
  commandId: string;
  prompt: string;
  zh: boolean;
}): UiEvent[] {
  const { sessionId, streamId, commandId, prompt, zh } = params;
  let seq = params.startSeq;
  const turnId = `turn-${commandId}`;
  const make = (type: string, payload: Record<string, unknown>): UiEvent => {
    seq += 1;
    return {
      version: contract.version,
      event_id: `demo-evt-${sessionId}-${seq}`,
      session_id: sessionId,
      stream_id: streamId,
      turn_id: turnId,
      seq,
      emitted_at: new Date().toISOString(),
      type,
      payload,
    } as UiEvent;
  };
  const reply = zh
    ? "当前是**免登录纯静态交互演示版**，由真实 `gpt-6-luna` 与 Wright 后端录制并在浏览器内回放，不会调用外部模型或执行服务器命令。\n\n"
      + "点击页面顶部的 **4 个推荐任务**，即可体验现场按需添加能力积木、`@审查` 预设子 Agent、个人记忆出口审批（允许/拒绝双分支），以及右侧 Diff、上下文与**查看模型请求**。\n\n"
      + "想在自己的项目里运行完整版 Wright，可以前往 [GitHub](https://github.com/lffzdd/wright) 一键本地安装。"
    : "This is the **sign-in-free static interactive demo** recorded from real `gpt-6-luna` and the real Wright backend, replaying in your browser without a live model or server shell.\n\n"
      + "Pick any of the **4 preset tasks** in the top bar to try mid-turn capability block assembly, `@Review` preset subagent collaboration, personal memory egress approvals (both Allow and Deny), diffs, context breakdown, and **View model requests**.\n\n"
      + "To run full Wright on your own repository, install it locally from [GitHub](https://github.com/lffzdd/wright).";

  const chunks: UiEvent[] = [];
  for (let i = 0; i < reply.length; i += 14) {
    chunks.push(make("content.delta", { piece: reply.slice(i, i + 14) }));
  }
  return [
    make("command.accepted", { command_id: commandId, command: "turn.submit", prompt, queued: false, duplicate: false }),
    make("session.status_changed", { session_id: sessionId, lifecycle: "open", execution: "running", queue_reason: "" }),
    make("turn.started", { prompt, references: [], attachments: [], message_index: 1, command_id: commandId }),
    make("session.status_changed", { session_id: sessionId, turn_signal: "model_turn_started" }),
    ...chunks,
    make("content.final", { content: reply }),
    make("session.status_changed", { session_id: sessionId, lifecycle: "open", execution: "idle", queue_reason: "" }),
    make("turn.completed", { command_id: commandId, run_id: `demo-run-${seq}`, turn_elapsed_ms: 420 }),
  ];
}

export function summaryFromSnapshot(snapshot: Snapshot, labelOverride?: string): SessionSummary {
  return {
    ...snapshot.session,
    user_goal: labelOverride || snapshot.session.user_goal,
    active: true,
    talked_at: new Date().toISOString(),
  };
}
