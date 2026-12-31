import type { ReactNode } from "react";
import { CapabilityTopbar } from "../components/panels/CapabilityTopbar";
import type { ToolsHost } from "../components/panels/tools/ToolsPage";
import { SchedulesPage, ToolsPage, Workbench, WorksPage } from "./parts";
import type { WorkbenchHost } from "../components/works/Workbench";
import type { WorksHost } from "../components/works/worksEntries";

/** A screen that replaces the conversation in the main area. */
export type Page = "tools" | "schedules" | "works" | "workbench";

export function MainPage({
  page, railToggle, sessionTitle, projectId, onBack, onChanged, openSession, bench, actions, tools,
}: {
  page: Page; railToggle: ReactNode; sessionTitle?: string; projectId: string | null;
  onBack: () => void; onChanged: () => void; openSession: (id: string) => Promise<void>;
  bench: Omit<WorkbenchHost, "railToggle" | "openSession" | "onStart" | "onEdit" | "onManage">;
  actions: Omit<WorksHost, "works">;
  tools: ToolsHost;
}) {
  if (page === "workbench") {
    return <Workbench key={bench.works.editor.visit} railToggle={railToggle} openSession={openSession}
      onStart={actions.onStart} onEdit={actions.onEdit} onManage={actions.onManage} {...bench} />;
  }
  if (page === "tools") {
    return <main className="conversation capability-main">
      <ToolsPage key={`${projectId} ${tools.place.visit}`} {...tools} projectId={projectId} railToggle={railToggle}
        sessionTitle={sessionTitle} onBack={onBack} />
    </main>;
  }
  return <main className="conversation capability-main">
    <CapabilityTopbar railToggle={railToggle} sessionTitle={sessionTitle} onBack={onBack} />
    {page === "works" && <WorksPage works={bench.works} onError={bench.onError} {...actions} />}
    {page === "schedules" && <SchedulesPage projectId={projectId} works={bench.works.works}
      openSession={openSession} onChanged={onChanged} />}
  </main>;
}
