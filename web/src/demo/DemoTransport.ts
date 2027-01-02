import { getLocale, type Locale } from "../i18n";
import type { Socket, Transport } from "../transport";
import type { Snapshot, UiEvent } from "../types";
import { dispatchDemoRequest, emptyChanges, emptyReview, type LiveSessionView } from "./demoRoutes";
import {
  clone, fallbackEvents, jsonResponse, matchScenario, resolveShared, rewriteEvent,
  type DemoBranch, type DemoFixture, type DemoScenario,
} from "./fixture";

type DemoSpeed = "normal" | "instant";

interface QueuedStart {
  prompt: string;
  commandId: string;
  scenario: DemoScenario | null;
}

interface PendingPause {
  scenario: DemoScenario;
  requestId: string;
  turnCommandId: string;
}

interface LiveSession extends LiveSessionView {
  queuedStart: QueuedStart | null;
  pendingPause: PendingPause | null;
  timers: number[];
}

class DemoSocket implements Socket {
  readyState: number = WebSocket.CONNECTING;
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((message: MessageEvent) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;

  constructor(
    private readonly onSend: (data: string) => void,
    private readonly onClosed: () => void,
  ) {}

  emitOpen(): void {
    if (this.readyState === WebSocket.CLOSED) return;
    this.readyState = WebSocket.OPEN;
    this.onopen?.(new Event("open"));
  }

  emitEvent(event: UiEvent): void {
    if (this.readyState !== WebSocket.OPEN) return;
    this.onmessage?.(new MessageEvent("message", { data: JSON.stringify(event) }));
  }

  send(data: string): void {
    if (this.readyState !== WebSocket.OPEN) return;
    this.onSend(data);
  }

  close(): void {
    if (this.readyState === WebSocket.CLOSED) return;
    this.readyState = WebSocket.CLOSED;
    this.onClosed();
  }
}

function delayFor(event: UiEvent, speed: DemoSpeed): number {
  if (speed === "instant") return 0;
  if (event.type === "content.delta") return 16;
  if (event.type === "reasoning.delta") return 22;
  if (event.type === "tool.planned" || event.type === "tool.running") return 150;
  if (event.type === "tool.finished" || event.type === "interaction.requested") return 200;
  if (event.type === "turn.completed") return 100;
  return 38;
}

function parseBody(init?: RequestInit): Record<string, unknown> {
  if (!init?.body || typeof init.body !== "string") return {};
  try {
    return JSON.parse(init.body) as Record<string, unknown>;
  } catch {
    return {};
  }
}

/** Browser-only Transport that serves recorded real-backend fixtures and streams interactive branches. */
export class DemoTransport implements Transport {
  private readonly fixture: DemoFixture;
  private readonly speed: DemoSpeed;
  private readonly onLocaleChange?: (locale: Locale) => void;
  private preferences: Record<string, unknown> = {};
  private memory: Record<string, unknown> = {};
  private sessions = new Map<string, LiveSession>();
  private sockets = new Map<string, DemoSocket>();
  private counter = 0;

  constructor(
    fixture: DemoFixture,
    options: { speed?: DemoSpeed; onLocaleChange?: (locale: Locale) => void } = {},
  ) {
    this.fixture = fixture;
    this.speed = options.speed ?? "normal";
    this.onLocaleChange = options.onLocaleChange;
    this.reset();
  }

  reset(): void {
    for (const session of this.sessions.values()) this.clearTimers(session);
    for (const sock of this.sockets.values()) sock.close();
    this.sessions.clear();
    this.sockets.clear();
    this.counter = 0;
    this.preferences = clone(this.fixture.bootstrap.preferences);
    this.memory = clone(this.fixture.bootstrap.memory);
    for (const item of this.fixture.initial_sessions) {
      const snap = clone(item.snapshot);
      this.sessions.set(item.session_id, {
        id: item.session_id,
        streamId: snap.stream_id,
        seq: snap.last_seq,
        label: snap.session.user_goal ?? "",
        archived: false,
        snapshot: snap,
        blocks: item.blocks ? resolveShared(item.blocks, this.fixture.shared) : null,
        changes: clone(item.changes),
        review: clone(item.review),
        git: clone(item.git),
        grants: clone(item.grants),
        skills: clone(item.skills),
        contextDetails: clone(item.context_details),
        contextRequest: clone(item.context_request),
        turnRequests: clone(item.turn_requests),
        recordedRequests: clone(item.recorded_requests),
        subagentTimelines: clone(item.subagent_timelines ?? {}),
        files: clone(item.files),
        queuedStart: null,
        pendingPause: null,
        timers: [],
      });
    }
  }

  /** Creates a fresh session ready to stream one of the recorded preset scenarios. */
  startScenario(scenarioId: string): string {
    const scenario = this.fixture.scenarios.find((item) => item.id === scenarioId);
    if (!scenario) throw new Error(`Unknown demo scenario: ${scenarioId}`);
    const session = this.createLiveSession(
      scenario.permission_mode,
      scenario.title,
      scenario.initial_snapshot,
      scenario.initial_blocks ?? null,
    );
    session.queuedStart = { prompt: scenario.prompt, commandId: `cmd-${++this.counter}`, scenario };
    return session.id;
  }

  open(path: string): Socket {
    const url = new URL(path, "http://demo.local");
    const match = url.pathname.match(/^\/api\/v1\/sessions\/([^/]+)\/stream$/);
    const sessionId = match ? decodeURIComponent(match[1]) : "";
    const socket = new DemoSocket(
      (raw) => this.handleSocketCommand(sessionId, raw),
      () => { if (this.sockets.get(sessionId) === socket) this.sockets.delete(sessionId); },
    );
    this.sockets.set(sessionId, socket);
    const schedule = (fn: () => void) => (
      this.speed === "instant" ? queueMicrotask(fn) : window.setTimeout(fn, 10)
    );
    schedule(() => {
      socket.emitOpen();
      const session = this.sessions.get(sessionId);
      if (session?.queuedStart) {
        const queued = session.queuedStart;
        session.queuedStart = null;
        this.runTurn(session, queued.commandId, queued.prompt, queued.scenario);
      }
    });
    return socket;
  }

  async request(path: string, init?: RequestInit): Promise<Response> {
    const method = (init?.method ?? "GET").toUpperCase();
    const body = parseBody(init);
    return dispatchDemoRequest(path, method, body, {
      fixture: this.fixture,
      preferences: this.preferences,
      memory: this.memory,
      sessions: this.sessions,
      createSession: (payload) => this.handleCreateSession(payload),
      submitTurn: (session, payload) => this.handleHttpSubmitTurn(session as LiveSession, payload),
      deleteSession: (sessionId) => {
        const target = this.sessions.get(sessionId);
        if (target) this.clearTimers(target);
        this.sessions.delete(sessionId);
      },
      onLocaleChange: this.onLocaleChange,
      readOnlyError: () => this.demoReadOnlyError(),
    });
  }

  private handleCreateSession(body: Record<string, unknown>): Response {
    const resumeId = typeof body.resume === "string" ? body.resume : "";
    if (resumeId && this.sessions.has(resumeId)) {
      return jsonResponse(clone(this.sessions.get(resumeId)!.snapshot));
    }
    const mode = typeof body.permission_mode === "string" ? body.permission_mode : "default";
    const session = this.createLiveSession(mode, "", this.fixture.scenarios[0].initial_snapshot, null);
    return jsonResponse(clone(session.snapshot));
  }

  private handleHttpSubmitTurn(session: LiveSession, body: Record<string, unknown>): Response {
    const prompt = String(body.prompt ?? "");
    const commandId = String(body.command_id ?? `cmd-${++this.counter}`);
    const scenario = matchScenario(prompt, this.fixture.scenarios);
    if (!session.label) session.label = prompt.slice(0, 32);
    if (scenario?.initial_blocks) {
      session.blocks = resolveShared(scenario.initial_blocks, this.fixture.shared);
    }
    const sock = this.sockets.get(session.id);
    if (sock && sock.readyState === WebSocket.OPEN) {
      this.runTurn(session, commandId, prompt, scenario);
    } else {
      session.queuedStart = { prompt, commandId, scenario };
    }
    return jsonResponse({ accepted: true, command_id: commandId });
  }

  private handleSocketCommand(sessionId: string, raw: string): void {
    const session = this.sessions.get(sessionId);
    if (!session) return;
    let cmd: Record<string, unknown>;
    try {
      cmd = JSON.parse(raw) as Record<string, unknown>;
    } catch {
      return;
    }
    const type = String(cmd.type ?? "");
    const commandId = String(cmd.command_id ?? `cmd-${++this.counter}`);

    if (type === "turn.submit") {
      const prompt = String(cmd.prompt ?? "");
      if (!session.label) session.label = prompt.slice(0, 32);
      this.runTurn(session, commandId, prompt, matchScenario(prompt, this.fixture.scenarios));
      return;
    }
    if (type === "interaction.respond") {
      const pending = session.pendingPause;
      const answer = String(cmd.answer ?? "deny");
      if (!pending) return;
      session.pendingPause = null;
      const approved = answer === "add" || answer.startsWith("allow");
      const branchKey: "allow" | "deny" = approved ? "allow" : "deny";
      const branch = pending.scenario.branches[branchKey] ?? pending.scenario.branches.allow;
      this.playBranch(session, branch, commandId, pending.turnCommandId, pending.requestId);
    }
  }

  private runTurn(session: LiveSession, commandId: string, prompt: string, scenario: DemoScenario | null): void {
    this.clearTimers(session);
    if (!scenario) {
      const events = fallbackEvents({
        sessionId: session.id, streamId: session.streamId, startSeq: session.seq,
        commandId, prompt, zh: getLocale() === "zh-CN",
      });
      this.streamEvents(session, events, () => { session.snapshot.last_seq = session.seq; });
      return;
    }

    const reqId = scenario.pause_request_id ? `req-${++this.counter}` : undefined;
    const events = scenario.pre_pause_events.map((ev) => rewriteEvent(ev, {
      sessionId: session.id, streamId: session.streamId, seq: ++session.seq, commandId, requestId: reqId,
    }));

    this.streamEvents(session, events, () => {
      if (scenario.pause_request_id && reqId) {
        session.pendingPause = { scenario, requestId: reqId, turnCommandId: commandId };
        if (scenario.pause_blocks) {
          session.blocks = resolveShared(scenario.pause_blocks, this.fixture.shared);
        }
        if (scenario.pause_panels) {
          const panels = clone(scenario.pause_panels) as Partial<Snapshot>;
          session.snapshot = {
            ...session.snapshot,
            plan: panels.plan ?? session.snapshot.plan,
            context_breakdown: panels.context_breakdown ?? session.snapshot.context_breakdown,
            accessed_files: panels.accessed_files ?? session.snapshot.accessed_files,
            usage: panels.usage ?? session.snapshot.usage,
            last_seq: session.seq,
          };
        }
      } else {
        this.applyCompletedBranch(session, scenario.branches.allow);
      }
    });
  }

  private playBranch(
    session: LiveSession, branch: DemoBranch, respondCommandId: string, turnCommandId: string, requestId: string,
  ): void {
    const events = branch.events.map((ev) => rewriteEvent(ev, {
      sessionId: session.id,
      streamId: session.streamId,
      seq: ++session.seq,
      commandId: ev.type === "command.accepted" || ev.type === "command.rejected" ? respondCommandId : turnCommandId,
      requestId,
    }));
    this.streamEvents(session, events, () => this.applyCompletedBranch(session, branch));
  }

  private applyCompletedBranch(session: LiveSession, branch: DemoBranch): void {
    const snap = clone(branch.final_snapshot);
    snap.session.session_id = session.id;
    snap.session.project_id = this.fixture.project_id;
    snap.session.active = true;
    snap.session.user_goal = session.label || snap.session.user_goal;
    snap.stream_id = session.streamId;
    snap.last_seq = session.seq;
    session.snapshot = snap;
    if (branch.blocks) session.blocks = resolveShared(branch.blocks, this.fixture.shared);
    session.changes = clone(branch.changes);
    session.review = clone(branch.review);
    session.git = clone(branch.git);
    session.grants = clone(branch.grants);
    session.skills = clone(branch.skills);
    session.contextDetails = clone(branch.context_details);
    session.contextRequest = clone(branch.context_request);
    session.turnRequests = clone(branch.turn_requests);
    session.recordedRequests = clone(branch.recorded_requests);
    session.subagentTimelines = clone(branch.subagent_timelines ?? {});
    session.files = { ...session.files, ...clone(branch.files) };
  }

  private streamEvents(session: LiveSession, events: UiEvent[], onDone: () => void): void {
    if (this.speed === "instant") {
      const sock = this.sockets.get(session.id);
      for (const ev of events) {
        session.snapshot.last_seq = ev.seq;
        sock?.emitEvent(ev);
      }
      onDone();
      return;
    }
    let elapsed = 0;
    events.forEach((ev, index) => {
      elapsed += delayFor(ev, this.speed);
      const timer = window.setTimeout(() => {
        session.snapshot.last_seq = ev.seq;
        this.sockets.get(session.id)?.emitEvent(ev);
        if (index === events.length - 1) onDone();
      }, elapsed);
      session.timers.push(timer);
    });
  }

  private createLiveSession(
    permissionMode: string, label: string, template: Snapshot, initialBlocks: Record<string, unknown> | null,
  ): LiveSession {
    const base = clone(template);
    const id = `demo-${++this.counter}`;
    const streamId = `stream-${id}`;
    base.session.session_id = id;
    base.session.project_id = this.fixture.project_id;
    base.session.permission_mode = permissionMode;
    base.session.user_goal = label;
    base.session.active = true;
    base.stream_id = streamId;
    base.last_seq = 0;
    base.history = [];
    base.timeline = [];
    base.pending_interactions = [];

    const session: LiveSession = {
      id, streamId, seq: 0, label, archived: false,
      snapshot: base,
      blocks: initialBlocks ? resolveShared(initialBlocks, this.fixture.shared) : null,
      changes: emptyChanges(),
      review: emptyReview(id),
      git: clone(this.fixture.bootstrap.git),
      grants: clone(this.fixture.initial_sessions[0].grants),
      skills: clone(this.fixture.initial_sessions[0].skills),
      contextDetails: {},
      contextRequest: null,
      turnRequests: {},
      recordedRequests: {},
      subagentTimelines: {},
      files: {},
      queuedStart: null,
      pendingPause: null,
      timers: [],
    };
    this.sessions.set(id, session);
    return session;
  }

  private clearTimers(session: LiveSession): void {
    for (const timer of session.timers) window.clearTimeout(timer);
    session.timers = [];
  }

  private demoReadOnlyError(): Response {
    const zh = getLocale() === "zh-CN";
    const message = zh
      ? "当前为免登录静态演示版，保存或执行本地操作需在电脑上安装 Wright。"
      : "This action requires a local Wright backend and is read-only in the static demo.";
    return jsonResponse({ detail: { message } }, 400);
  }
}
