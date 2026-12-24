import { Plugs } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { McpConfigView, ViewState } from "../../types";

type Waiting = { name: string; summary?: string };

/** Asks once about the MCP servers a repository brings along. The answer is kept for the project. */
function McpApproval({ waiting, answer }: {
  waiting: Waiting[]; answer: (name: string, approved: boolean) => Promise<unknown>;
}) {
  const tr = useT();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!waiting.length) return null;
  const answerAll = async (approved: boolean) => {
    setBusy(true); setError("");
    try {
      for (const server of waiting) await answer(server.name, approved);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };
  return <div className="mcp-approval runbar" role="group" aria-label={tr("web.mcp.approval")}>
    <Plugs size={14} aria-hidden="true" />
    <div className="mcp-approval-text">
      <span>{tr("web.mcp.approval")}</span>
      {waiting.map((server) => <code key={server.name} title={server.summary}>{server.name}: {server.summary}</code>)}
      {error && <span className="form-error" role="alert">{error}</span>}
    </div>
    <button type="button" className="button" disabled={busy} onClick={() => { void answerAll(false); }}>{tr("web.mcp.refuse")}</button>
    <button type="button" className="button primary" disabled={busy} onClick={() => { void answerAll(true); }}>
      {tr("web.mcp.approve")}
    </button>
  </div>;
}

/** In an open session, where an approved server connects at once. */
export function SessionMcpApproval({ state }: { state: ViewState }) {
  const waiting = (state.mcp_servers ?? []).filter((server) => server.status === "untrusted" && server.reason === "unasked");
  return <McpApproval waiting={waiting}
    answer={(name, approved) => api.trustMcpServer(state.session.session_id, name, approved)} />;
}

function unanswered(config: McpConfigView): Waiting[] {
  return config.servers.filter((server) => server.approval === "unasked" && server.enabled !== false && !server.problem);
}

/** Before a session runs, so that its first turn already has the servers. */
export function ProjectMcpApproval({ projectId }: { projectId: string | null }) {
  const [view, setView] = useState<{ projectId: string; waiting: Waiting[] } | null>(null);
  useEffect(() => {
    if (!projectId) return undefined;
    let current = true;
    // The question is an extra here; the Settings page reports a file that cannot be read.
    api.mcpConfig(projectId).then(unanswered)
      .then((waiting) => { if (current) setView({ projectId, waiting }); }, () => undefined);
    return () => { current = false; };
  }, [projectId]);
  if (!projectId || view?.projectId !== projectId) return null;
  return <McpApproval waiting={view.waiting} answer={async (name, approved) => {
    setView({ projectId, waiting: unanswered(await api.approveMcpServer(projectId, name, approved)) });
  }} />;
}
