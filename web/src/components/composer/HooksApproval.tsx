import { Lightning } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { ProjectHooksView, ViewState } from "../../types";
import { ApprovalBar } from "./ApprovalBar";

function HooksApproval({ view, answer }: {
  view: ProjectHooksView | undefined; answer: (approved: boolean) => Promise<unknown>;
}) {
  const tr = useT();
  if (view?.status !== "unasked") return null;
  const rows = view.hooks.map((hook, index) => ({
    key: `${hook.event}-${index}`,
    text: `${hook.event}${["", "*"].includes(hook.matcher) ? "" : ` (${hook.matcher})`}: ${hook.command}`,
  }));
  return <ApprovalBar icon={<Lightning size={14} aria-hidden="true" />} question={tr("web.hooks.approval")} rows={rows}
    approve={tr("web.hooks.approve")} refuse={tr("web.hooks.refuse")} answer={answer} />;
}

/** In an open session, where approved hooks run from then on. */
export function SessionHooksApproval({ state }: { state: ViewState }) {
  return <HooksApproval view={state.project_hooks}
    answer={(approved) => api.trustProjectHooks(state.session.session_id, approved)} />;
}

/** Before a session runs, so that its first turn already has the hooks. */
export function ProjectHooksApproval({ projectId }: { projectId: string | null }) {
  const [loaded, setLoaded] = useState<{ projectId: string; view: ProjectHooksView } | null>(null);
  useEffect(() => {
    if (!projectId) return undefined;
    let current = true;
    // The question is an extra here; the Settings page reports what cannot be read.
    api.projectHooks(projectId).then((view) => { if (current) setLoaded({ projectId, view }); }, () => undefined);
    return () => { current = false; };
  }, [projectId]);
  if (!projectId || loaded?.projectId !== projectId) return null;
  return <HooksApproval view={loaded.view} answer={async (approved) => {
    setLoaded({ projectId, view: await api.approveProjectHooks(projectId, approved) });
  }} />;
}
