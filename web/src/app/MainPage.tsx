import type { ReactNode } from "react";
import { CapabilityTopbar } from "../components/panels/CapabilityTopbar";
import { SchedulesPage, SkillsPage, Workbench } from "./parts";
import type { WorkbenchHost } from "../components/works/Workbench";

/** A screen that replaces the conversation in the main area. */
export type Page = "skills" | "schedules" | "workbench";

export function MainPage({ page, railToggle, sessionTitle, projectId, onBack, onChanged, openSession, bench }: {
  page: Page; railToggle: ReactNode; sessionTitle?: string; projectId: string | null;
  onBack: () => void; onChanged: () => void; openSession: (id: string) => Promise<void>;
  bench: Omit<WorkbenchHost, "railToggle" | "openSession">;
}) {
  if (page === "workbench") {
    return <Workbench key={bench.works.editing} railToggle={railToggle} openSession={openSession} {...bench} />;
  }
  return <main className="conversation capability-main">
    <CapabilityTopbar railToggle={railToggle} sessionTitle={sessionTitle} onBack={onBack} />
    {page === "skills" && <SkillsPage projectId={projectId} onChanged={onChanged} />}
    {page === "schedules" && <SchedulesPage projectId={projectId} works={bench.works.works}
      openSession={openSession} onChanged={onChanged} />}
  </main>;
}
