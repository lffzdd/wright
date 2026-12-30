import { CaretDown, Desktop, GitFork, ShieldCheck, Warning } from "@phosphor-icons/react";
import type { ReactNode } from "react";
import { useT } from "../../i18n";
import type { ExecutionMode } from "../../types";
import { MenuButton } from "../ui/Menu";
import type { Draft } from "./draft";
import { FolderChoice, type Folders } from "./FolderChoice";
import type { WorktreeSetup } from "./useWorktreeSetup";
import { WorktreeStart } from "./WorktreeStart";

/** Where a new session works and how its commands run. */
export function EnvironmentChoice({
  sessionId, draft, updateDraft, git = false, folders, setup, preset,
}: {
  sessionId: string;
  draft: Draft;
  updateDraft: (sessionId: string, patch: (current: Draft) => Draft) => void;
  git?: boolean;
  folders?: Folders;
  /** How new worktrees of this project start, where it can be chosen. */
  setup?: WorktreeSetup;
  /** The choice of what it is done with. */
  preset?: ReactNode;
}) {
  const tr = useT();
  const local = (draft.environment ?? "local") === "local";
  const host = draft.execution_mode === "host";
  const setEnvironment = (environment: "local" | "worktree") => updateDraft(sessionId, (current) => ({ ...current, environment }));
  const setExecution = (execution_mode: ExecutionMode) => updateDraft(
    sessionId, (current) => ({ ...current, execution_mode, executionModeChosen: true }),
  );
  return <div className="environment-choice">
    <div className="environment-pills">
      {folders && <FolderChoice {...folders} />}
      {preset}
      {(git || !local) && <MenuButton className="env-pill" label={tr("web.environment_label")} title={tr("web.environment_label")} align="start" wide items={[
        { label: tr("web.work_here"), hint: tr("web.current_help"), checked: local, onSelect: () => setEnvironment("local") },
        { label: tr("web.isolated_option"), hint: git ? tr("web.isolated_help") : tr("web.isolated_requires_git"), checked: !local, disabled: !git, onSelect: () => setEnvironment("worktree") },
      ]}>{local ? <Desktop size={13} /> : <GitFork size={13} />}<span>{local ? tr("web.work_here") : tr("web.isolated_option")}</span><CaretDown size={10} weight="bold" /></MenuButton>}
      {!local && setup?.view && <WorktreeStart view={setup.view} save={setup.save} branch={draft.branch ?? ""}
        onBranch={(branch) => updateDraft(sessionId, (current) => ({ ...current, branch }))} />}
      <MenuButton className={`env-pill${host ? " warn" : ""}`} label={tr("web.execution_label")} title={tr("web.execution_label")} align="start" wide items={[
        { label: tr("web.execution.sandbox"), hint: tr("web.execution.sandbox_help"), checked: !host, onSelect: () => setExecution("sandbox") },
        { label: tr("web.execution.host"), hint: tr("web.execution.host_help"), checked: host, onSelect: () => setExecution("host") },
      ]}>{host ? <Warning size={13} /> : <ShieldCheck size={13} />}<span>{tr(host ? "web.execution.host" : "web.execution.sandbox")}</span><CaretDown size={10} weight="bold" /></MenuButton>
    </div>
    {host && <p className="hint environment-warning">{tr("web.execution.host_help")}</p>}
  </div>;
}
