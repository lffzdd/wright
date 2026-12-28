import { CaretDown, FolderSimplePlus, GitBranch, Plus } from "@phosphor-icons/react";
import { useBranches } from "../../app/useBranches";
import type { useGitStatus } from "../../app/useGitStatus";
import { useMoveSession, type MoveSession } from "../../app/useMoveSession";
import { useT } from "../../i18n";
import type { BranchView, SessionSummary } from "../../types";
import { relativeTime } from "../panels/memory/labels";
import { MenuButton, type MenuEntry } from "../ui/Menu";

const IDLE = new Set(["idle", "completed", "failed", "cancelled", "closed"]);

/** Remote branches that have no local one yet, and none that Wright made for a session elsewhere. */
function choices(branches: BranchView[]): BranchView[] {
  const local = new Set(branches.filter(({ remote }) => !remote).map(({ name }) => name));
  return branches.filter(({ name, remote, elsewhere }) => {
    if (remote) return !local.has(name.slice(name.indexOf("/") + 1));
    return !(elsewhere && name.startsWith("wright/"));
  });
}

/** The branch in view: switching it, starting a new one, and for an open session the way to another directory. */
export function SessionBranch({ session, projectId, repo, git, move, onError }: {
  session: SessionSummary | undefined;
  projectId: string | null;
  /** Whether the project is a Git repository. */
  repo: unknown;
  git: Pick<ReturnType<typeof useGitStatus>, "branch" | "uncommitted" | "refreshNow">;
  move: MoveSession;
  onError: (reason: unknown) => void;
}) {
  const tr = useT();
  const busy = !IDLE.has(session?.execution ?? "idle");
  const moving = useMoveSession({
    session, git: Boolean(repo), uncommitted: git.uncommitted, busy,
    move: (...choice) => move(...choice).then(git.refreshNow),
  });
  const branches = useBranches({ projectId, uncommitted: git.uncommitted, onSwitched: git.refreshNow, onError });
  if (!git.branch) return null;
  const contents = <>
    <GitBranch size={12} /><span title={git.branch}>{git.branch}</span>
    {git.uncommitted ? <span className="dirty" title={tr("web.uncommitted_help")}>
      {tr("web.uncommitted", { count: git.uncommitted })}</span> : null}
  </>;
  if (!repo) return <span className="branch-pill chip">{contents}</span>;

  const label = tr("web.move.menu", { branch: git.branch });
  const chip = <>{contents}<CaretDown size={10} weight="bold" /></>;
  // A directory of its own goes with a branch of its own.
  if (session?.environment === "worktree") {
    return <MenuButton className="branch-pill chip" label={label} align="start" wide items={moving}>{chip}</MenuButton>;
  }
  const still = busy || branches.switching;
  const rowOf = (item: BranchView): MenuEntry => ({
    label: item.name,
    hint: item.elsewhere ? tr("web.branches.elsewhere") : undefined,
    checked: item.name === git.branch && !item.remote,
    disabled: still || Boolean(item.elsewhere),
    end: item.used_at ? <span className="menu-time">{relativeTime(tr, new Date(item.used_at * 1_000).toISOString())}</span> : null,
    onSelect: () => { if (item.name !== git.branch) void branches.switchTo(item.name); },
  });
  const listed = branches.branches && choices(branches.branches);
  const found = listed ?? [];
  return <MenuButton className="branch-pill chip" label={label} align="start" wide onOpen={branches.load}
    search={tr("web.branches.search")}
    items={[...busy ? [{ section: tr("web.branches.busy") }] : [], ...listed ? found.map(rowOf) : [{ section: tr("web.branches.loading") }]]}
    whenNew={(name) => ({
      label: tr("web.branches.create_named", { name }), icon: <Plus size={14} />, disabled: still,
      onSelect: () => { void branches.create(name); },
    })}
    pinned={[
      { label: tr("web.branches.new"), icon: <Plus size={14} />, disabled: still, onSelect: () => { void branches.askName(git.branch); } },
      ...moving.map((item) => ({ ...item, icon: <FolderSimplePlus size={14} /> })),
    ]}>{chip}</MenuButton>;
}
