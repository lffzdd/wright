import { CaretDown, GitBranch, Wrench } from "@phosphor-icons/react";
import { useState } from "react";
import { useT } from "../../i18n";
import type { WorktreeSetupView } from "../../types";
import { MenuButton } from "../ui/Menu";
import { ApprovalBar } from "./ApprovalBar";
import type { WorktreeSetup } from "./useWorktreeSetup";
import { WorktreeSetupDialog } from "./WorktreeSetupDialog";

const SEARCH_FROM = 9;

/** The branch a new worktree starts from, and what gets it ready. */
export function WorktreeStart({ view, save, branch, onBranch }: {
  view: WorktreeSetupView;
  save: WorktreeSetup["save"];
  branch: string;
  onBranch: (branch: string) => void;
}) {
  const tr = useT();
  const [editing, setEditing] = useState(false);
  const current = view.branches.find((item) => item.current)?.name ?? "";
  // A branch that was deleted since is not shown as chosen; sending says that it is gone.
  const shown = branch || current || tr("web.worktree.detached");
  const parts = [
    view.files_total > 0 && tr("web.worktree.files_count", { count: view.files_total }),
    view.commands.length > 0 && tr("web.worktree.commands_count", { count: view.commands.length }),
  ].filter(Boolean).join(" · ");
  return <>
    {view.branches.length > 0 && <MenuButton className="env-pill" label={tr("web.worktree.branch_label")} title={tr("web.worktree.branch_label")}
      align="start" wide search={view.branches.length >= SEARCH_FROM ? tr("web.worktree.branch_search") : undefined}
      items={view.branches.map((item) => ({
        label: item.name,
        hint: item.current ? tr("web.worktree.current_branch") : undefined,
        checked: item.name === (branch || current),
        onSelect: () => onBranch(item.current ? "" : item.name),
      }))}><GitBranch size={13} /><span className="env-pill-text">{tr("web.worktree.from", { branch: shown })}</span>
      <CaretDown size={10} weight="bold" /></MenuButton>}
    <button type="button" className="env-pill" title={tr("web.worktree.setup_title")} aria-haspopup="dialog" onClick={() => setEditing(true)}>
      <Wrench size={13} /><span className="env-pill-text">{parts || tr("web.worktree.setup")}</span></button>
    {editing && <WorktreeSetupDialog view={view} save={save} close={() => setEditing(false)} />}
  </>;
}

/** Asks about commands that came with the repository, before the worktree they would run in exists. */
export function WorktreeSetupApproval({ setup }: { setup: WorktreeSetup }) {
  const tr = useT();
  if (setup.view?.status !== "unasked") return null;
  return <ApprovalBar icon={<Wrench size={14} aria-hidden="true" />} question={tr("web.worktree.approval")}
    rows={setup.view.commands.map((command, index) => ({ key: `${index}`, text: command }))}
    approve={tr("web.hooks.approve")} refuse={tr("web.hooks.refuse")} answer={setup.answer} />;
}
