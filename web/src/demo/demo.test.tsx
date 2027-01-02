/// <reference types="vite/client" />
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { setLocale, type Locale } from "../i18n";
import { parseEvent } from "../protocol";
import { setTransport } from "../transport";
import type { Snapshot, UiEvent } from "../types";
import contract from "../ui-event-contract.json";
import { DemoBanner } from "./DemoBanner";
import { DemoTransport } from "./DemoTransport";
import {
  fallbackEvents, matchScenario, resolveShared, rewriteEvent,
  type DemoBranch, type DemoFixture, type DemoScenario,
} from "./fixture";

const recordedModules = import.meta.glob<DemoFixture>("../../demo-data/demo-fixture.*.json", {
  eager: true, import: "default",
});

function loadRecorded(locale: Locale): DemoFixture | null {
  for (const [path, mod] of Object.entries(recordedModules)) {
    if (path.endsWith(`demo-fixture.${locale}.json`)) return mod;
  }
  return null;
}

function makeEvent(
  sessionId: string, streamId: string, seq: number, type: string, payload: Record<string, unknown>,
): UiEvent {
  return {
    version: contract.version,
    event_id: `evt-${seq}`,
    session_id: sessionId,
    stream_id: streamId,
    turn_id: "turn-1",
    seq,
    emitted_at: new Date(1_700_000_000_000 + seq * 1000).toISOString(),
    type,
    payload,
  } as UiEvent;
}

function minimalSnapshot(sessionId: string, streamId: string): Snapshot {
  return {
    stream_id: streamId,
    last_seq: 0,
    session: {
      session_id: sessionId,
      project_id: "ledger-demo",
      model: "gpt-6-luna",
      status: "idle",
      active: true,
      user_goal: "Demo",
      execution: "idle",
      lifecycle: "open",
      permission_mode: "default",
      interaction_mode: "agent",
      execution_mode: "sandbox",
      environment: "local",
    },
    history: [],
    timeline: [],
    active_turn: null,
    plan: { objective: "", status: "empty", revision: 0, steps: [] },
    pending_interactions: [],
    notices: [],
    queued_commands: [],
    queue_depth: 0,
    usage: {
      prompt_tokens: 100, completion_tokens: 20, total_tokens: 120,
      request_prompt_tokens: 100, request_completion_tokens: 20, request_total_tokens: 120,
      context_tokens: 100, context_limit: 128000,
    },
  };
}

function minimalBranch(
  sessionId: string, streamId: string, reply: string, kind: "permission" | "ask_user", choice: string,
  blocks?: Record<string, unknown>,
): DemoBranch {
  const snap = minimalSnapshot(sessionId, streamId);
  snap.timeline = [{ id: "a1", kind: "text", role: "assistant", text: reply, order: 1 }];
  return {
    events: [
      makeEvent(sessionId, streamId, 6, "command.accepted", { command_id: "resp-1", command: "interaction.respond" }),
      makeEvent(sessionId, streamId, 7, "interaction.resolved", {
        request_id: "req-orig", kind, status: choice === "deny" ? "denied" : "approved", choice,
      }),
      makeEvent(sessionId, streamId, 8, "session.status_changed", {
        session_id: sessionId, turn_signal: "model_turn_started",
      }),
      makeEvent(sessionId, streamId, 9, "content.delta", { piece: reply }),
      makeEvent(sessionId, streamId, 10, "content.final", { content: reply }),
      makeEvent(sessionId, streamId, 11, "session.status_changed", {
        session_id: sessionId, lifecycle: "open", execution: "idle", queue_reason: "",
      }),
      makeEvent(sessionId, streamId, 12, "turn.completed", {
        command_id: "cmd-orig", run_id: "r1", turn_elapsed_ms: 420,
      }),
    ],
    final_snapshot: snap,
    blocks: blocks ?? null,
    changes: {
      scope: "working", environment: "local", baseline: "HEAD",
      local_warning: false, git: true, changes: [], revision: "1",
    },
    review: {
      scope: "session", session_id: sessionId, execution_root: "/workspace/ledger",
      changes: [], unowned_changes: [], revision: "1", semantics: "session",
    },
    git: { git: true, branch: "main", dirty: 0 },
    grants: { version: "1", session: [], project: [], user: [], builtin: [] },
    skills: { skills: [] },
    context_details: {},
    context_request: { messages: [], tools: [] },
    turn_requests: { "0": ["req-demo-1"] },
    recorded_requests: { "req-demo-1": { id: "req-demo-1", request: { messages: [{ role: "user", content: "hi" }] } } },
    subagent_timelines: {},
    files: {},
    memory: { facts: [], episodes: [], commitments: [], changes: [] },
  };
}

function syntheticBlocks(on: string[]): Record<string, unknown> {
  return {
    blocks: [
      { id: "project", group: "context", prompt_tokens: 120, tool_tokens: 0, tools: [] },
      { id: "read", group: "tools", prompt_tokens: 80, tool_tokens: 300, tools: ["read"] },
      { id: "edit", group: "tools", prompt_tokens: 90, tool_tokens: 420, tools: ["edit"] },
    ],
    on,
  };
}

function syntheticFixture(): DemoFixture {
  const sid = "s-orig";
  const st = "st-orig";
  const snap = minimalSnapshot(sid, st);
  const welcome = minimalSnapshot("demo-welcome", "stream-demo-welcome");
  welcome.timeline = [
    { id: "u0", kind: "text", role: "user", text: "Fix balance", order: 1 },
    { id: "a0", kind: "text", role: "assistant", text: "All 9 tests passed.", order: 2 },
  ];

  const blocksScenario: DemoScenario = {
    id: "suggest_blocks",
    title: "Add blocks mid-turn",
    subtitle: "Capability blocks",
    prompt: "Add dark mode to static/style.css.",
    keywords: ["dark mode", "style.css"],
    permission_mode: "acceptEdits",
    initial_snapshot: snap,
    initial_blocks: { $ref: "s_blocks_min" } as unknown as Record<string, unknown>,
    pre_pause_events: [
      makeEvent(sid, st, 1, "command.accepted", {
        command_id: "cmd-orig", command: "turn.submit", prompt: "Add dark mode", queued: false, duplicate: false,
      }),
      makeEvent(sid, st, 2, "session.status_changed", {
        session_id: sid, lifecycle: "open", execution: "running", queue_reason: "",
      }),
      makeEvent(sid, st, 3, "turn.started", {
        prompt: "Add dark mode", references: [], attachments: [], message_index: 1, command_id: "cmd-orig",
      }),
      makeEvent(sid, st, 4, "interaction.requested", {
        request_id: "req-orig",
        call_id: "c-orig",
        kind: "ask_user",
        question: "Add to this conversation: edit?",
        context: "",
        options: ["add", "skip"],
        blocks: ["edit"],
      }),
      makeEvent(sid, st, 5, "session.status_changed", {
        session_id: sid, lifecycle: "open", execution: "waiting_for_input", queue_reason: "",
      }),
    ],
    pause_request_id: "req-orig",
    pause_panels: null,
    pause_blocks: { $ref: "s_blocks_min" } as unknown as Record<string, unknown>,
    branches: {
      allow: minimalBranch(
        sid, st, "Added dark mode to static/style.css.", "ask_user", "add",
        syntheticBlocks(["project", "read", "edit"]),
      ),
      deny: minimalBranch(
        sid, st, "No edit tool available; kept read-only.", "ask_user", "skip",
        syntheticBlocks(["project", "read"]),
      ),
    },
  };

  const egressScenario: DemoScenario = {
    id: "egress_memory",
    title: "Memory egress guard",
    subtitle: "Personal memory protection",
    prompt: "Add my email to CONTRIBUTING.md.",
    keywords: ["email", "contributing"],
    permission_mode: "acceptEdits",
    initial_snapshot: snap,
    pre_pause_events: [
      makeEvent(sid, st, 1, "command.accepted", {
        command_id: "cmd-orig", command: "turn.submit", prompt: "add email", queued: false, duplicate: false,
      }),
      makeEvent(sid, st, 2, "session.status_changed", {
        session_id: sid, lifecycle: "open", execution: "running", queue_reason: "",
      }),
      makeEvent(sid, st, 3, "turn.started", {
        prompt: "add email", references: [], attachments: [], message_index: 1, command_id: "cmd-orig",
      }),
      makeEvent(sid, st, 4, "interaction.requested", {
        request_id: "req-orig",
        call_id: "c-orig",
        kind: "permission",
        tool_name: "edit",
        subject: "CONTRIBUTING.md",
        reason: "This operation needs approval",
        risk_flags: ["writes_files", "memory_egress"],
        targets: ["/workspace/ledger/CONTRIBUTING.md"],
        choices: [
          {
            id: "allow_once", label: "Allow once", scope: "This invocation only",
            persistence: "Not saved", lifetime: "once", resource_kind: "invocation", operations: [], resource: {},
          },
          {
            id: "deny", label: "Deny", scope: "No execution",
            persistence: "Not saved", lifetime: "once", resource_kind: "invocation", operations: [], resource: {},
          },
        ],
        principal: "demo",
        operation: "file_write",
        grant_summary: "This invocation only: /workspace/ledger/CONTRIBUTING.md",
        preview: "",
        cwd: "/workspace/ledger",
        command: "",
        http_method: "",
        http_target: "",
        shell_note: "",
        execution_mode: "sandbox",
        preview_truncated: false,
        risk_level: "elevated",
        sandbox_readable: [],
        sandbox_writable: [],
        sandbox_reads_openly: false,
        in_project_root: true,
      }),
      makeEvent(sid, st, 5, "session.status_changed", {
        session_id: sid, lifecycle: "open", execution: "waiting_for_input", queue_reason: "",
      }),
    ],
    pause_request_id: "req-orig",
    pause_panels: null,
    branches: {
      allow: minimalBranch(sid, st, "Approved and updated CONTRIBUTING.md.", "permission", "allow_once"),
      deny: minimalBranch(sid, st, "Cancelled write; email stayed private.", "permission", "deny"),
    },
  };

  return {
    schema_version: 2,
    locale: "en",
    recorded_at: "2027-01-02T00:00:00Z",
    model: "gpt-6-luna",
    project_id: "ledger-demo",
    shared: { s_blocks_min: syntheticBlocks(["project", "read"]) },
    bootstrap: {
      preferences: {
        interface_language: "en", theme: "light", inspector_open: false, inspector_width: null,
        supported: [{ id: "en", label: "English" }, { id: "zh-CN", label: "简体中文" }], note: "",
      },
      project: {
        project_id: "ledger-demo", name: "ledger", root: "/workspace/ledger",
        model: "gpt-6-luna", models: ["gpt-6-luna"],
      },
      workspaces: {
        selected_project_id: "ledger-demo",
        projects: [{
          project_id: "ledger-demo", name: "ledger", root: "/workspace/ledger", selected: true, exists: true,
        }],
      },
      runtime_settings: { settings: [], revision: "1" },
      workspace_settings: { settings: [], revision: "1" },
      permission_defaults: { mode: "default", read_only_commands: true, rules: [], revision: "1" },
      commands: [],
      memory: { facts: [], episodes: [], commitments: [], changes: [] },
      memory_summary: { fact_count: 0, episode_count: 0, commitment_count: 0 },
      skills: { skills: [], errors: [] },
      skill_switches: { skills: [] },
      schedules: [],
      mcp: { servers: [] },
      hooks: { events: [] },
      project_hooks: { trusted: true, hooks: [] },
      hook_runs: { runs: [] },
      release: { current: "0.1.0", latest: null, available: false },
      usage: { days: [], totals: {} },
      secrets: { storage: "file", keys: [] },
      git: { git: true, branch: "main", dirty: 0 },
      trees: { "": { path: "", entries: [] } },
      files: {},
      routes: {
        "/api/v1/works": { works: [] },
        "/api/v1/settings/blocks": { $ref: "s_blocks_min" },
      },
    },
    initial_sessions: [{
      scenario_id: "fix_bug",
      session_id: "demo-welcome",
      snapshot: welcome,
      blocks: { $ref: "s_blocks_min" } as unknown as Record<string, unknown>,
      changes: {
        scope: "working", environment: "local", baseline: "HEAD",
        local_warning: false, git: true, changes: [], revision: "0",
      },
      review: {
        scope: "session", session_id: "demo-welcome", execution_root: "/workspace/ledger",
        changes: [], unowned_changes: [], revision: "0", semantics: "session",
      },
      git: { git: true, branch: "main", dirty: 0 },
      grants: { version: "1", session: [], project: [], user: [], builtin: [] },
      skills: { skills: [] },
      context_details: {},
      context_request: null,
      turn_requests: { "0": ["req-welcome-1"] },
      recorded_requests: { "req-welcome-1": { id: "req-welcome-1", request: { messages: [] } } },
      subagent_timelines: {},
      files: {},
    }],
    scenarios: [blocksScenario, egressScenario],
  };
}

function assertNoUnresolvedRefs(value: unknown, path = "$"): void {
  if (value === null || typeof value !== "object") return;
  if (Array.isArray(value)) {
    value.forEach((item, idx) => assertNoUnresolvedRefs(item, `${path}[${idx}]`));
    return;
  }
  const obj = value as Record<string, unknown>;
  expect("$ref" in obj, `unresolved $ref at ${path}`).toBe(false);
  for (const [k, v] of Object.entries(obj)) assertNoUnresolvedRefs(v, `${path}.${k}`);
}

afterEach(() => {
  cleanup();
  setTransport(null);
  window.history.replaceState(null, "", "/");
});

describe("DemoTransport and interactive demo", () => {
  it("resolves shared refs, matches prompts, and generates valid fallback events", () => {
    const fixture = syntheticFixture();
    const resolved = resolveShared(fixture.bootstrap.routes?.["/api/v1/settings/blocks"], fixture.shared) as {
      on: string[];
    };
    expect(resolved.on).toEqual(["project", "read"]);
    assertNoUnresolvedRefs(resolved);

    expect(matchScenario("Add dark mode to static/style.css.", fixture.scenarios)?.id).toBe("suggest_blocks");
    expect(matchScenario("please update style.css", fixture.scenarios)?.id).toBe("suggest_blocks");
    expect(matchScenario("what is the weather", fixture.scenarios)).toBeNull();

    for (const zh of [false, true]) {
      const events = fallbackEvents({
        sessionId: "demo-1", streamId: "stream-1", startSeq: 0, commandId: "cmd-1", prompt: "hello", zh,
      });
      for (const ev of events) {
        expect(parseEvent(ev, { sessionId: "demo-1", streamId: "stream-1" }).ok).toBe(true);
      }
    }
  });

  it("handles suggest_blocks (add/skip), egress approval (allow/deny), and locale switch in real App", async () => {
    setLocale("en");
    const fixture = syntheticFixture();
    const onSwitchLocale = vi.fn();
    const transport = new DemoTransport(fixture, { speed: "instant" });
    setTransport(transport);
    window.history.replaceState(null, "", "/#session=demo-welcome");

    const runScenario = (id: string) => {
      window.location.hash = `session=${encodeURIComponent(transport.startScenario(id))}`;
    };

    render(
      <>
        <DemoBanner
          scenarios={fixture.scenarios}
          locale="en"
          onRunScenario={runScenario}
          onReset={() => transport.reset()}
          onSwitchLocale={onSwitchLocale}
        />
        <App />
      </>,
    );

    await screen.findByText("All 9 tests passed.");
    const nav = within(screen.getByRole("navigation", { name: /Preset demo tasks/i }));

    // Mid-turn block offer: Add branch
    fireEvent.click(nav.getByRole("button", { name: "Add blocks mid-turn" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Add$/i }));
    await screen.findByText("Added dark mode to static/style.css.");

    // Mid-turn block offer: Don't add branch
    fireEvent.click(nav.getByRole("button", { name: "Add blocks mid-turn" }));
    fireEvent.click(await screen.findByRole("button", { name: /Don[’']t add|Skip/i }));
    await screen.findByText("No edit tool available; kept read-only.");

    // Egress guard: Allow once & Deny branches
    fireEvent.click(nav.getByRole("button", { name: "Memory egress guard" }));
    fireEvent.click(await screen.findByRole("button", { name: /Allow once/i }));
    await screen.findByText("Approved and updated CONTRIBUTING.md.");

    fireEvent.click(nav.getByRole("button", { name: "Memory egress guard" }));
    fireEvent.click(await screen.findByRole("button", { name: /Deny/i }));
    await screen.findByText("Cancelled write; email stayed private.");

    // Banner language toggle
    fireEvent.click(screen.getByRole("button", { name: "中文" }));
    expect(onSwitchLocale).toHaveBeenCalledWith("zh-CN");
  });

  it("validates recorded bilingual fixtures, requests, subagent timelines, and route sweep when generated", async () => {
    const enFixture = loadRecorded("en");
    const zhFixture = loadRecorded("zh-CN");
    if (!enFixture || !zhFixture) return;

    for (const fixture of [enFixture, zhFixture]) {
      expect(fixture.schema_version).toBe(2);
      expect(JSON.stringify(fixture)).not.toContain("/Users/");
      expect(fixture.scenarios.map((s) => s.id)).toEqual([
        "fix_bug", "suggest_blocks", "preset_review", "egress_memory",
      ]);

      for (const sc of fixture.scenarios) {
        let seq = 0;
        const sid = `check-${fixture.locale}-${sc.id}`;
        const st = `stream-${fixture.locale}-${sc.id}`;
        for (const raw of sc.pre_pause_events) {
          const rewritten = rewriteEvent(raw, {
            sessionId: sid, streamId: st, seq: ++seq, commandId: "c1", requestId: "r1",
          });
          const parsed = parseEvent(rewritten, { sessionId: sid, streamId: st });
          expect(parsed.ok, `${fixture.locale}/${sc.id} pre ${raw.type} failed`).toBe(true);
        }
        for (const [bname, br] of Object.entries(sc.branches)) {
          let bSeq = seq;
          for (const raw of br.events) {
            const rewritten = rewriteEvent(raw, {
              sessionId: sid, streamId: st, seq: ++bSeq, commandId: "c2", requestId: "r1",
            });
            const parsed = parseEvent(rewritten, { sessionId: sid, streamId: st });
            expect(parsed.ok, `${fixture.locale}/${sc.id}/${bname} ${raw.type} failed`).toBe(true);
          }
          const combined = [...sc.pre_pause_events, ...br.events];
          const endedIdle = combined.some(
            (ev) => ev.type === "session.status_changed" && ev.payload.execution === "idle",
          );
          expect(endedIdle, `${fixture.locale}/${sc.id}/${bname} missing idle status`).toBe(true);
          const turn0Reqs = br.turn_requests["0"] ?? [];
          expect(turn0Reqs.length, `${fixture.locale}/${sc.id}/${bname} turn_requests`).toBeGreaterThan(0);
          for (const reqId of turn0Reqs) {
            expect(reqId in br.recorded_requests, `${fixture.locale}/${sc.id}/${bname} missing ${reqId}`).toBe(true);
          }
          if (sc.id === "preset_review") {
            const timelines = Object.values(br.subagent_timelines ?? {}) as Array<{
              items?: unknown[];
              requests?: string[];
            }>;
            expect(timelines.length).toBeGreaterThan(0);
            expect((timelines[0].items ?? []).length).toBeGreaterThan(0);
            for (const subReq of timelines[0].requests ?? []) {
              expect(subReq in br.recorded_requests, `missing subagent request ${subReq}`).toBe(true);
            }
          }
        }
      }

      // Route sweep: every key read-only panel endpoint returns HTTP 200 with zero unresolved $ref
      const probe = new DemoTransport(fixture, { speed: "instant" });
      const pid = fixture.project_id;
      const paths = [
        "/api/v1/works",
        "/api/v1/works/review/checks",
        "/api/v1/works/review/file",
        "/api/v1/settings/blocks",
        "/api/v1/settings/blocks/edit/prompt",
        "/api/v1/settings/fonts",
        "/api/v1/reminders",
        `/api/v1/workspaces/${pid}/memory`,
        `/api/v1/workspaces/${pid}/skills`,
        `/api/v1/workspaces/${pid}/skills/review?scope=builtin`,
        `/api/v1/workspaces/${pid}/schedules`,
        `/api/v1/workspaces/${pid}/branches`,
        `/api/v1/workspaces/${pid}/works/recent`,
        "/api/v1/sessions/demo-welcome/blocks",
        "/api/v1/sessions/demo-welcome/turns/0/requests",
      ];
      for (const path of paths) {
        const res = await probe.request(path);
        expect(res.status, `${fixture.locale} GET ${path}`).toBe(200);
        const data = await res.json();
        assertNoUnresolvedRefs(data, `${fixture.locale}:${path}`);
      }
    }

    // Real <App /> replay on recorded English fixture: welcome -> suggest_blocks (Add) -> egress_memory (Deny)
    setLocale("en");
    const transport = new DemoTransport(enFixture, { speed: "instant" });
    setTransport(transport);
    window.history.replaceState(null, "", "/#session=demo-welcome");

    render(
      <>
        <DemoBanner
          scenarios={enFixture.scenarios}
          locale="en"
          onRunScenario={(id) => { window.location.hash = `session=${encodeURIComponent(transport.startScenario(id))}`; }}
          onReset={() => transport.reset()}
          onSwitchLocale={() => undefined}
        />
        <App />
      </>,
    );

    await screen.findByText(/9 tests/i);
    const nav = within(screen.getByRole("navigation", { name: /Preset demo tasks/i }));
    fireEvent.click(nav.getByRole("button", { name: "Add blocks mid-turn" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Add$/i }));
    await waitFor(() => {
      expect(screen.getByText(/prefers-color-scheme: dark/i)).toBeTruthy();
    });

    fireEvent.click(nav.getByRole("button", { name: "Memory egress guard" }));
    fireEvent.click(await screen.findByRole("button", { name: /Deny/i }));
    await waitFor(() => {
      expect(screen.getByText(/was denied/i)).toBeTruthy();
    });
  });
});
