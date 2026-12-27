import { useEffect, useState } from "react";
import { api } from "../../api";
import type { WorktreeSetupView } from "../../types";

export type WorktreeSetup = {
  view: WorktreeSetupView | null;
  save: (commands: string[], patterns: string[]) => Promise<void>;
  answer: (approved: boolean) => Promise<void>;
};

/** What new worktrees of a project start from and get. Read when somebody is about to make one. */
export function useWorktreeSetup(projectId: string | null, wanted: boolean): WorktreeSetup {
  const [loaded, setLoaded] = useState<{ projectId: string; view: WorktreeSetupView } | null>(null);
  useEffect(() => {
    if (!projectId || !wanted) return undefined;
    let current = true;
    // Without it a worktree can still be made, the way it always was.
    api.worktreeSetup(projectId).then((view) => { if (current) setLoaded({ projectId, view }); }, () => undefined);
    return () => { current = false; };
  }, [projectId, wanted]);
  const change = async (request: (id: string) => Promise<WorktreeSetupView>) => {
    if (projectId) setLoaded({ projectId, view: await request(projectId) });
  };
  return {
    view: loaded?.projectId === projectId ? loaded?.view ?? null : null,
    save: (commands, patterns) => change((id) => api.saveWorktreeSetup(id, commands, patterns)),
    answer: (approved) => change((id) => api.trustWorktreeSetup(id, approved)),
  };
}
