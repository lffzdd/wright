import { Desktop, DownloadSimple, GitFork } from "@phosphor-icons/react";
import { useT } from "../../i18n";

/** Marks where a session went on in another directory. */
export function MovedDivider({ environment, branch }: { environment?: "local" | "worktree"; branch?: string }) {
  const tr = useT();
  return <p className="wake-divider">
    {environment === "worktree" ? <GitFork size={12} aria-hidden="true" /> : <Desktop size={12} aria-hidden="true" />}
    <span>{tr(environment === "worktree" ? "web.move.went_worktree" : "web.move.went_local")}</span>
    {branch && <code title={branch}>{branch}</code>}
  </p>;
}

/** Marks the end of what came from another coding agent. */
export function ImportedDivider({ tool }: { tool: string }) {
  const tr = useT();
  return <p className="wake-divider"><DownloadSimple size={12} aria-hidden="true" /><span>{tr("web.import.came_from", { name: tool })}</span></p>;
}
