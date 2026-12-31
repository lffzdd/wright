/// <reference types="vite/client" />
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import App from "../App";
import { setLocale } from "../i18n";
import { parseEvent } from "../protocol";
import { setTransport } from "../transport";
import type { Snapshot, UiEvent } from "../types";
import contract from "../ui-event-contract.json";
import { DemoBanner } from "./DemoBanner";
import { DemoTransport } from "./DemoTransport";
import { fallbackEvents, matchScenario, rewriteEvent, type DemoBranch, type DemoFixture } from "./fixture";

const recordedModules = import.meta.glob<DemoFixture>("../../demo-data/demo-fixture.json", {
  eager: true, import: "default",
});
const recordedFixture = (Object.values(recordedModules)[0] as DemoFixture | undefined) ?? null;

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

function minimalBranch(sessionId: string, streamId: string, reply: string, choice: string): DemoBranch {
  const snap = minimalSnapshot(sessionId, streamId);
  snap.timeline = [{ id: "a1", kind: "text", role: "assistant", text: reply, order: 1 }];
  return {
    events: [
      makeEvent(sessionId, streamId, 6, "command.accepted", { command_id: "resp-1", command: "interaction.respond" }),
      makeEvent(sessionId, streamId, 7, "interaction.resolved", {
        request_id: "req-orig", kind: "permission", status: choice === "deny" ? "denied" : "approved", choice,
      }),
      makeEvent(sessionId, streamId, 8, "session.status_changed", {
        session_id: sessionId, turn_signal: "model_turn_started",
      }),
      makeEvent(sessionId, streamId, 9, "content.delta", { piece: reply }),
      makeEvent(sessionId, streamId, 10, "content.final", { content: reply }),
      makeEvent(sessionId, streamId, 11, "session.status_changed", {
        session_id: sessionId, lifecycle: "open", execution: "idle", queue_reason: "",
      }),
      makeEvent(sessionId, streamId, 12, "turn.completed", { command_id: "cmd-orig", run_id: "r1", turn_elapsed_ms: 50 }),
    ],
    final_snapshot: snap,
    changes: { scope: "working", environment: "local", baseline: "HEAD", local_warning: false, git: true, changes: [], revision: "1" },
    review: { scope: "session", session_id: sessionId, execution_root: "/workspace/ledger", changes: [], unowned_changes: [], revision: "1", semantics: "session" },
    git: { git: true, branch: "main", dirty: 0 },
    grants: { version: "1", session: [], project: [], user: [], builtin: [] },
    skills: { skills: [] },
    context_details: {},
    context_request: { messages: [], tools: [] },
    turn_requests: {},
    recorded_requests: {},
    files: {},
    memory: { facts: [], episodes: [], commitments: [], changes: [] },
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
  return {
    schema_version: 1,
    recorded_at: "2026-12-29T00:00:00Z",
    model: "gpt-6-luna",
    project_id: "ledger-demo",
    bootstrap: {
      preferences: {
        interface_language: "zh-CN", theme: "light", inspector_open: false, inspector_width: null,
        supported: [{ id: "en", label: "English" }, { id: "zh-CN", label: "简体中文" }], note: "",
      },
      project: { project_id: "ledger-demo", name: "ledger", root: "/workspace/ledger", model: "gpt-6-luna", models: ["gpt-6-luna"] },
      workspaces: {
        selected_project_id: "ledger-demo",
        projects: [{ project_id: "ledger-demo", name: "ledger", root: "/workspace/ledger", selected: true, exists: true }],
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
    },
    initial_sessions: [{
      scenario_id: "fix_bug",
      session_id: "demo-welcome",
      snapshot: welcome,
      changes: { scope: "working", environment: "local", baseline: "HEAD", local_warning: false, git: true, changes: [], revision: "0" },
      review: { scope: "session", session_id: "demo-welcome", execution_root: "/workspace/ledger", changes: [], unowned_changes: [], revision: "0", semantics: "session" },
      git: { git: true, branch: "main", dirty: 0 },
      grants: { version: "1", session: [], project: [], user: [], builtin: [] },
      skills: { skills: [] },
      context_details: {},
      context_request: null,
      turn_requests: {},
      recorded_requests: {},
      files: {},
    }],
    scenarios: [{
      id: "egress_authors",
      title_zh: "触发个人记忆出口审批",
      title_en: "Trigger memory egress approval",
      subtitle_zh: "长期记忆保护",
      subtitle_en: "Personal memory guard",
      prompt: "把我的邮箱加到 CONTRIBUTING.md 里，方便贡献者联系我。",
      keywords: ["邮箱", "contributing"],
      permission_mode: "acceptEdits",
      initial_snapshot: snap,
      pre_pause_events: [
        makeEvent(sid, st, 1, "command.accepted", { command_id: "cmd-orig", command: "turn.submit", prompt: "add email", queued: false, duplicate: false }),
        makeEvent(sid, st, 2, "session.status_changed", { session_id: sid, lifecycle: "open", execution: "running", queue_reason: "" }),
        makeEvent(sid, st, 3, "turn.started", { prompt: "add email", references: [], attachments: [], message_index: 1, command_id: "cmd-orig" }),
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
        makeEvent(sid, st, 5, "session.status_changed", { session_id: sid, lifecycle: "open", execution: "waiting_for_input", queue_reason: "" }),
      ],
      pause_request_id: "req-orig",
      pause_panels: null,
      branches: {
        allow: minimalBranch(sid, st, "Approved and updated CONTRIBUTING.md.", "allow_once"),
        deny: minimalBranch(sid, st, "Cancelled write; email stayed private.", "deny"),
      },
    }],
  };
}

afterEach(() => {
  cleanup();
  setTransport(null);
  window.history.replaceState(null, "", "/");
});

describe("DemoTransport and interactive demo", () => {
  it("matches prompts by exact text or keywords and generates valid fallback protocol events", () => {
    const fixture = syntheticFixture();
    expect(matchScenario("把我的邮箱加到 CONTRIBUTING.md 里，方便贡献者联系我。", fixture.scenarios)?.id).toBe("egress_authors");
    expect(matchScenario("帮我把邮箱写进文档", fixture.scenarios)?.id).toBe("egress_authors");
    expect(matchScenario("今天天气怎么样", fixture.scenarios)).toBeNull();

    const events = fallbackEvents({
      sessionId: "demo-1", streamId: "stream-1", startSeq: 0, commandId: "cmd-1", prompt: "hello", zh: true,
    });
    for (const ev of events) {
      expect(parseEvent(ev, { sessionId: "demo-1", streamId: "stream-1" }).ok).toBe(true);
    }
  });

  it("pauses on approval and plays both allow and deny branches inside real App", async () => {
    setLocale("zh-CN");
    const fixture = syntheticFixture();
    const transport = new DemoTransport(fixture, { speed: "instant" });
    setTransport(transport);
    window.history.replaceState(null, "", "/#session=demo-welcome");

    const runScenario = (id: string) => {
      const sid = transport.startScenario(id);
      window.location.hash = `session=${encodeURIComponent(sid)}`;
    };

    render(
      <>
        <DemoBanner scenarios={fixture.scenarios} onRunScenario={runScenario} onReset={() => transport.reset()} />
        <App />
      </>,
    );

    await screen.findByText("All 9 tests passed.");

    // Run approval scenario and click Allow once
    fireEvent.click(screen.getByRole("button", { name: "触发个人记忆出口审批" }));
    const allowBtn = await screen.findByRole("button", { name: /允许一次|Allow once/i });
    fireEvent.click(allowBtn);
    await screen.findByText("Approved and updated CONTRIBUTING.md.");

    // Run approval scenario again and click Deny
    fireEvent.click(screen.getByRole("button", { name: "触发个人记忆出口审批" }));
    const denyBtn = await screen.findByRole("button", { name: /拒绝|Deny/i });
    fireEvent.click(denyBtn);
    await screen.findByText("Cancelled write; email stayed private.");
  });

  it("validates every recorded event in demo-fixture.json when generated", async () => {
    if (!recordedFixture) return;
    const fixture = recordedFixture;
    expect(fixture.scenarios.map((s) => s.id)).toEqual(["explain", "fix_bug", "dark_mode", "egress_authors"]);

    // Protocol contract validation on every recorded frame across all scenarios and branches
    for (const sc of fixture.scenarios) {
      let seq = 0;
      const sid = `check-${sc.id}`;
      const st = `stream-${sc.id}`;
      for (const raw of sc.pre_pause_events) {
        const rewritten = rewriteEvent(raw, { sessionId: sid, streamId: st, seq: ++seq, commandId: "c1", requestId: "r1" });
        const parsed = parseEvent(rewritten, { sessionId: sid, streamId: st });
        expect(parsed.ok, `${sc.id} pre event ${raw.type} failed: ${parsed.ok ? "" : parsed.reason}`).toBe(true);
      }
      for (const [branchName, br] of Object.entries(sc.branches)) {
        let bSeq = seq;
        for (const raw of br.events) {
          const rewritten = rewriteEvent(raw, { sessionId: sid, streamId: st, seq: ++bSeq, commandId: "c2", requestId: "r1" });
          const parsed = parseEvent(rewritten, { sessionId: sid, streamId: st });
          expect(parsed.ok, `${sc.id}/${branchName} event ${raw.type} failed: ${parsed.ok ? "" : parsed.reason}`).toBe(true);
        }
        const combined = [...sc.pre_pause_events, ...br.events];
        const endedIdle = combined.some(
          (ev) => ev.type === "session.status_changed" && ev.payload.execution === "idle",
        );
        expect(endedIdle, `${sc.id}/${branchName} should emit trailing idle status`).toBe(true);
      }
    }

    // Smoke-replay the recorded egress approval scenario (deny branch) in real <App />
    setLocale("zh-CN");
    const transport = new DemoTransport(fixture, { speed: "instant" });
    setTransport(transport);
    window.history.replaceState(null, "", "/#session=demo-welcome");
    render(
      <>
        <DemoBanner
          scenarios={fixture.scenarios}
          onRunScenario={(id) => { window.location.hash = `session=${encodeURIComponent(transport.startScenario(id))}`; }}
          onReset={() => transport.reset()}
        />
        <App />
      </>,
    );

    await screen.findByText(/9 项测试全部通过/);
    fireEvent.click(screen.getByRole("button", { name: "触发个人记忆出口审批" }));
    const denyBtn = await screen.findByRole("button", { name: /拒绝|Deny/i });
    fireEvent.click(denyBtn);
    await waitFor(() => {
      expect(screen.getByText(/已拦截并取消写入/)).toBeTruthy();
    });
  });
});
