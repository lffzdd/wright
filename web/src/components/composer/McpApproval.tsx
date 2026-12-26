import { Plugs } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { McpConfigView, ViewState } from "../../types";
import { ApprovalBar } from "./ApprovalBar";

type Waiting = { name: string; summary?: string };

function McpApproval({ waiting, answer }: {
  waiting: Waiting[]; answer: (name: string, approved: boolean) => Promise<unknown>;
}) {
  const tr = useT();
  if (!waiting.length) return null;
  return <ApprovalBar icon={<Plugs size={14} aria-hidden="true" />} question={tr("web.mcp.approval")}
    rows={waiting.map((server) => ({ key: server.name, text: `${server.name}: ${server.summary}` }))}
    approve={tr("web.mcp.approve")} refuse={tr("web.mcp.refuse")}
    answer={async (approved) => {
      for (const server of waiting) await answer(server.name, approved);
    }} />;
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
