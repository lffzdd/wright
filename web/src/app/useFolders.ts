import type { useDrafts } from "./useDrafts";
import type { useWorkspaces } from "./useWorkspaces";

/** Which folder a new conversation works in, and what it takes to choose another one or none. */
export function useFolders({ workspaces, drafts, name, begins, onLeave, add, onError }: {
  workspaces: ReturnType<typeof useWorkspaces>;
  drafts: Pick<ReturnType<typeof useDrafts>, "moveDraft">;
  name: string;
  /** A conversation is about to begin, so a folder that is added is meant for it. */
  begins: boolean;
  /** Clears what the page showed of the folder before. */
  onLeave: () => void;
  /** Asks for a folder that is not listed. Missing on a phone, which changes nothing on the computer. */
  add?: () => void;
  onError: (error: unknown) => void;
}) {
  /** Looks at another project. What was typed in this one waits there. */
  const onView = (projectId: string) => {
    workspaces.selectWorkspace(projectId);
    onLeave();
  };
  /** Has the conversation that is being written work in another folder. */
  const onPick = (projectId: string) => {
    drafts.moveDraft(`draft:${workspaces.projectKey()}`, `draft:${projectId}`);
    onView(projectId);
  };
  const register = async (path: string, cloneFrom?: string) => {
    const added = await workspaces.registerWorkspace(path, cloneFrom);
    if (begins) onPick(added);
  };
  return {
    register, onView,
    rows: workspaces.workspaces, current: workspaces.projectKey(), name, onPick, onAdd: add,
    onNone: add && (() => { workspaces.registerChat().then(onPick).catch(onError); }),
  };
}
