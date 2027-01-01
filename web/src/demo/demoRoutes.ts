import type { Snapshot } from "../types";
import { clone, jsonResponse, summaryFromSnapshot, type DemoBootstrap, type DemoFixture } from "./fixture";

export interface LiveSessionView {
  id: string;
  streamId: string;
  seq: number;
  label: string;
  archived: boolean;
  snapshot: Snapshot;
  changes: Record<string, unknown>;
  review: Record<string, unknown>;
  git: Record<string, unknown>;
  grants: Record<string, unknown>;
  skills: Record<string, unknown>;
  contextDetails: Record<string, unknown>;
  contextRequest: Record<string, unknown> | null;
  turnRequests: Record<string, string[]>;
  recordedRequests: Record<string, unknown>;
  files: Record<string, { path: string; content: string; binary: boolean; line_count?: number }>;
}

export interface RouteState {
  fixture: DemoFixture;
  preferences: Record<string, unknown>;
  memory: Record<string, unknown>;
  sessions: Map<string, LiveSessionView>;
  createSession: (body: Record<string, unknown>) => Response;
  submitTurn: (session: LiveSessionView, body: Record<string, unknown>) => Response;
  deleteSession: (sessionId: string) => void;
  readOnlyError: () => Response;
}

export function emptyChanges(): Record<string, unknown> {
  return {
    scope: "working", environment: "local", baseline: "HEAD",
    local_warning: false, git: true, changes: [], revision: "0",
  };
}

export function emptyReview(sessionId: string): Record<string, unknown> {
  return {
    scope: "session", session_id: sessionId, execution_root: "/workspace/ledger",
    changes: [], unowned_changes: [], revision: "0", semantics: "session",
  };
}

function findPatch(container: Record<string, unknown>, targetPath: string): Record<string, unknown> {
  const list = Array.isArray(container.changes) ? (container.changes as Array<Record<string, unknown>>) : [];
  const hit = list.find((item) => item.path === targetPath);
  if (hit) {
    return {
      path: targetPath,
      patch: hit.patch ?? "",
      binary: Boolean(hit.binary),
      truncated: Boolean(hit.truncated),
    };
  }
  return { path: targetPath, patch: "", binary: false, truncated: false };
}

function globalResponse(
  pathname: string, method: string, body: Record<string, unknown>, state: RouteState,
): Response | null {
  const boot = state.fixture.bootstrap;
  if (pathname === "/api/v1/health" || pathname === "/api/v1/auth/exchange") return jsonResponse({ ok: true });
  if (pathname === "/api/v1/preferences") {
    if (method === "PUT") Object.assign(state.preferences, body);
    return jsonResponse(clone(state.preferences));
  }
  const staticMap: Record<string, unknown> = {
    "/api/v1/project": boot.project,
    "/api/v1/workspaces": boot.workspaces,
    "/api/v1/commands": boot.commands,
    "/api/v1/settings": boot.runtime_settings,
    "/api/v1/settings/fonts": { families: [] },
    "/api/v1/settings/release": boot.release,
    "/api/v1/settings/usage": boot.usage,
    "/api/v1/settings/secrets": boot.secrets,
    "/api/v1/settings/hooks": boot.hooks,
    "/api/v1/settings/permissions": boot.permission_defaults,
    "/api/v1/settings/skills": boot.skill_switches,
    "/api/v1/settings/mcp": boot.mcp,
    "/api/v1/settings/memory/summary": boot.memory_summary,
    "/api/v1/settings/plugins": { plugins: [] },
    "/api/v1/settings/marketplaces": { marketplaces: [] },
  };
  if (pathname in staticMap) return jsonResponse(clone(staticMap[pathname]));
  return null;
}

function workspaceResponse(
  sub: string, params: URLSearchParams, method: string, body: Record<string, unknown>, state: RouteState,
): Response {
  const boot: DemoBootstrap = state.fixture.bootstrap;
  if (sub === "/sessions" && method === "POST") return state.createSession(body);
  if (sub === "/sessions") {
    const items = [...state.sessions.values()]
      .filter((s) => !s.archived)
      .reverse()
      .map((s) => summaryFromSnapshot(s.snapshot, s.label));
    return jsonResponse(items);
  }
  const staticMap: Record<string, unknown> = {
    "/settings": boot.workspace_settings,
    "/settings/permissions": boot.permission_defaults,
    "/settings/skills": boot.skill_switches,
    "/settings/mcp": boot.mcp,
    "/settings/memory/summary": boot.memory_summary,
    "/settings/hooks/project": boot.project_hooks,
    "/settings/hooks/runs": boot.hook_runs,
    "/memory": state.memory,
    "/skills": boot.skills,
    "/schedules": boot.schedules,
    "/terminals": { terminals: [] },
    "/git": boot.git,
    "/changes": emptyChanges(),
  };
  if (sub in staticMap) return jsonResponse(clone(staticMap[sub]));
  if (sub === "/tree") {
    const rel = params.get("path") ?? "";
    return jsonResponse(clone(boot.trees[rel] ?? { path: rel, entries: [] }));
  }
  if (sub === "/file") {
    const rel = params.get("path") ?? "";
    const file = boot.files[rel];
    return file ? jsonResponse(clone(file)) : jsonResponse({ detail: "File not found" }, 404);
  }
  if (sub === "/references" || sub === "/search") {
    return jsonResponse({ kind: params.get("kind") ?? "files", results: [] });
  }
  return state.readOnlyError();
}

function sessionResponse(
  sessionId: string, sub: string, params: URLSearchParams, method: string,
  body: Record<string, unknown>, state: RouteState,
): Response {
  const session = state.sessions.get(sessionId);
  if (!session) return jsonResponse({ detail: "Session not found" }, 404);
  const boot = state.fixture.bootstrap;

  if (sub === "/snapshot" || sub === "/preview") return jsonResponse(clone(session.snapshot));
  if (sub === "/turns" && method === "POST") return state.submitTurn(session, body);
  if (sub === "/changes") return jsonResponse(clone(session.changes));
  if (sub.startsWith("/changes/")) {
    return jsonResponse(findPatch(session.changes, decodeURIComponent(sub.slice("/changes/".length))));
  }
  if (sub === "/review") return jsonResponse(clone(session.review));
  if (sub === "/review/patch") return jsonResponse(findPatch(session.review, params.get("path") ?? ""));
  if (sub === "/git") return jsonResponse(clone(session.git));
  if (sub === "/grants") return jsonResponse(clone(session.grants));
  if (sub === "/skills") return jsonResponse(clone(session.skills));
  if (sub === "/sides") return jsonResponse({ sides: [] });
  if (sub === "/workspace") return jsonResponse(clone(boot.project));
  if (sub === "/tree") {
    const rel = params.get("path") ?? "";
    return jsonResponse(clone(boot.trees[rel] ?? { path: rel, entries: [] }));
  }
  if (sub === "/file") {
    const rel = params.get("path") ?? "";
    const file = session.files[rel] ?? boot.files[rel];
    return file ? jsonResponse(clone(file)) : jsonResponse({ detail: "File not found" }, 404);
  }
  if (sub === "/context/detail") {
    const cat = params.get("category") ?? "";
    return jsonResponse(clone(session.contextDetails[cat] ?? { category: cat, items: [] }));
  }
  if (sub === "/context/request") return jsonResponse(clone(session.contextRequest ?? { messages: [], tools: [] }));
  if (sub.startsWith("/turns/") && sub.endsWith("/requests")) {
    const ordinal = sub.split("/")[2] ?? "1";
    return jsonResponse({ requests: clone(session.turnRequests[ordinal] ?? []) });
  }
  if (sub.startsWith("/requests/")) {
    const reqId = decodeURIComponent(sub.slice("/requests/".length));
    return jsonResponse(clone(session.recordedRequests[reqId] ?? {}));
  }
  if (sub === "/label" && method === "POST") {
    session.label = String(body.label ?? session.label);
    session.snapshot.session.user_goal = session.label;
    return jsonResponse({ ok: true });
  }
  if (sub === "/archive" && method === "POST") { session.archived = true; return jsonResponse({ ok: true }); }
  if (sub === "/unarchive" && method === "POST") { session.archived = false; return jsonResponse({ ok: true }); }
  if (sub === "" && method === "DELETE") { state.deleteSession(sessionId); return jsonResponse({ ok: true }); }
  if (sub === "/policy" && method === "POST") {
    if (typeof body.permission_mode === "string") session.snapshot.session.permission_mode = body.permission_mode;
    return jsonResponse(clone(session.snapshot.session));
  }
  if (sub.startsWith("/commands/")) {
    return jsonResponse({ command_id: sub.slice("/commands/".length), status: "accepted" });
  }
  return state.readOnlyError();
}

export function dispatchDemoRequest(
  path: string, method: string, body: Record<string, unknown>, state: RouteState,
): Response {
  const url = new URL(path, "http://demo.local");
  const pathname = url.pathname;
  const global = globalResponse(pathname, method, body, state);
  if (global) return global;

  if (pathname === "/api/v1/sessions") {
    if (method === "POST") return state.createSession(body);
    const archived = url.searchParams.get("archived") === "true";
    const items = [...state.sessions.values()]
      .filter((s) => s.archived === archived)
      .reverse()
      .map((s) => summaryFromSnapshot(s.snapshot, s.label));
    return jsonResponse(items);
  }

  const wsMatch = pathname.match(/^\/api\/v1\/workspaces\/[^/]+(\/.*)$/);
  if (wsMatch) return workspaceResponse(wsMatch[1], url.searchParams, method, body, state);

  const sessMatch = pathname.match(/^\/api\/v1\/sessions\/([^/]+)(\/.*)?$/);
  if (sessMatch) {
    return sessionResponse(
      decodeURIComponent(sessMatch[1]), sessMatch[2] ?? "", url.searchParams, method, body, state,
    );
  }
  return state.readOnlyError();
}
