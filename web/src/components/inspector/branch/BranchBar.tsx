import { CaretDown, GitBranch } from "@phosphor-icons/react";
import { useState } from "react";
import { useWake } from "../wake";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { confirmDialog } from "../../ui/dialogs";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { branchApi, type BranchState, type PullRequest } from "./branchApi";
import { CommitDialog } from "./CommitDialog";
import { PublishDialog } from "./PublishDialog";
import { PullRequestCard } from "./PullRequestCard";
import { useBranch } from "./useBranch";

/** Puts a request into the composer, with a file the agent reads for it. */
export type Ask = (text: string, document?: { id: string; filename: string }) => void;

/** How far the work of this branch has come, and the next step for it. */
export function BranchBar({ sessionId, worktree, busy, changed, onChanged, onAsk }: {
  sessionId: string;
  /** The session has a worktree of its own, which can go once the work is merged. */
  worktree: boolean;
  busy: boolean;
  /** Changes whenever the files or commits may have. */
  changed: unknown;
  onChanged: () => void;
  onAsk?: Ask;
}) {
  const tr = useT();
  const { state, pullRequest, error, reload, opened, forget, current } = useBranch(sessionId, busy, changed);
  const [dialog, setDialog] = useState<"publish" | "commit" | null>(null);
  const wake = useWake();
  const [pending, setPending] = useState(false);
  const [note, setNote] = useState("");
  const [conflicts, setConflicts] = useState<string[]>([]);
  if (!state?.branch) return null;
  const { base = "", title = "", commits = 0, unpushed = 0, uncommitted = 0 } = state;
  const disabled = busy || pending;
  // On the main branch itself there is only pushing, and what came of it.
  if (!base && !(state.remote && unpushed) && !note) return null;

  const run = async (work: () => Promise<string | void>, meanwhile = "") => {
    setPending(true); setNote(meanwhile); setConflicts([]);
    try {
      await wake();
      const said = await work();
      if (current(sessionId)) setNote(said ?? "");
    } catch (reason) {
      if (current(sessionId)) setNote(reason instanceof Error ? reason.message : String(reason));
    }
    setPending(false);
    reload();
    onChanged();
  };
  const push = (message = "") => run(async () => {
    await branchApi.push(sessionId, message);
    return tr("web.branch.push_done");
  }, tr("web.branch.pushing"));
  const mergeHere = async () => {
    let include = true;
    if (!await confirmDialog({
      title: tr("web.branch.merge_here", { base }), message: tr("web.branch.merge_here_help", { base }),
      confirmLabel: tr("web.branch.merge"),
      check: uncommitted ? {
        label: tr("web.branch.include", { count: uncommitted }), initial: true, onChange: (value) => { include = value; },
      } : undefined,
    })) return;
    await run(async () => {
      const result = await branchApi.mergeHere(sessionId, include && uncommitted ? title : "");
      if (result.merged) return tr("web.branch.merge_done", { base });
      setConflicts(result.conflicts);
      return tr("web.branch.conflicts", { base, files: result.conflicts.join(tr("web.worktree.comma")) });
    });
  };
  const mergePullRequest = async (value: PullRequest) => {
    const failed = value.checks.some((check) => check.state === "failed" || check.state === "running");
    const warnings = [failed && tr("web.branch.merge_pr_unfinished"),
      uncommitted > 0 && tr("web.branch.merge_pr_uncommitted", { count: uncommitted })].filter(Boolean);
    if (!await confirmDialog({
      title: tr("web.branch.merge_pr_title", { number: value.number, base: value.base }),
      message: warnings.join(" ") || undefined, confirmLabel: tr("web.branch.merge"), danger: warnings.length > 0,
    })) return;
    await run(async () => {
      await branchApi.merge(sessionId, value.commit);
      return tr("web.branch.merge_done", { base: value.base });
    }, tr("web.branch.merging"));
  };
  const cleanUp = async () => {
    if (!await confirmDialog({
      title: tr("web.branch.clean_up"), message: tr("web.branch.clean_up_help"), confirmLabel: tr("web.branch.clean_up_confirm"),
    })) return;
    await run(async () => {
      const result = await branchApi.finish(sessionId);
      return tr(result.removed ? "web.branch.clean_up_done" : "web.branch.clean_up_kept", { path: result.path });
    });
  };
  const ask = (kind: "checks" | "comments", text: string) => () => void run(async () => {
    const { name, text: content } = await branchApi.problems(sessionId, kind);
    const document = await api.uploadDocument(sessionId, new File([content], name, { type: "text/plain" }));
    if (current(sessionId)) onAsk?.(text, document);
  });
  const resolveRemark = async (thread: string) => {
    forget(thread);
    try { await wake(); await branchApi.resolve(sessionId, thread); } catch (reason) {
      if (!current(sessionId)) return;
      setNote(reason instanceof Error ? reason.message : String(reason));
      reload();
    }
  };
  const resolve = (into: string) => onAsk?.(tr("web.branch.resolve_request", { base: into }));

  const merged = state.merged || (pullRequest?.state === "merged" && !unpushed);
  const finished = merged || pullRequest?.state === "open";
  const mergeEntry: MenuEntry[] = state.can_merge && !merged && (commits > 0 || uncommitted > 0)
    ? [{ label: tr("web.branch.merge_here", { base }), onSelect: () => void mergeHere() }] : [];
  const pushEntry: MenuEntry[] = state.remote && unpushed > 0
    ? [{ label: tr("web.branch.push_only"), onSelect: () => void push() }] : [];
  const actions = <BranchActions {...{ state, disabled, finished, merged, worktree, mergeEntry, pushEntry }}
    onCreate={() => setDialog("publish")} onPush={() => void push()} onCommit={() => setDialog("commit")} onMergeHere={() => void mergeHere()}
    onCleanUp={() => void cleanUp()} />;

  return <div className="branch-bar">
    <div className="branch-line">
      <GitBranch size={14} aria-hidden="true" />
      <span className="branch-route mono" title={base ? `${state.branch} → ${base}` : state.branch}>
        {state.branch}{base && <> → {base}</>}</span>
      <span className="branch-facts">{facts(state, merged, tr)}</span>
      {actions}
    </div>
    {pullRequest && <PullRequestCard value={pullRequest} disabled={disabled}
      onResolve={(thread) => void resolveRemark(thread)}
      onFix={onAsk && ask("checks", tr("web.branch.fix_request", { number: pullRequest.number }))}
      onAnswer={onAsk && ask("comments", tr("web.branch.answer_request", { number: pullRequest.number }))}>
      {pullRequest.state === "open" && <div className="branch-pr-actions">
        <span className="branch-facts">{tr(`web.branch.merge_state.${mergeState(pullRequest)}`, { base: pullRequest.base })}</span>
        {pullRequest.merge === "conflicts" && onAsk
          ? <button type="button" className="button sm outline" disabled={disabled}
            onClick={() => resolve(`origin/${pullRequest.base}`)}>{tr("web.branch.resolve")}</button>
          : <button type="button" className={`button sm ${mergeState(pullRequest) === "ready" && !uncommitted ? "primary" : "outline"}`}
            disabled={disabled || pullRequest.draft || pullRequest.merge !== "ready" || unpushed > 0}
            onClick={() => void mergePullRequest(pullRequest)}>{tr("web.branch.merge_pr")}</button>}
      </div>}
    </PullRequestCard>}
    {error && <p className="hint">{error}</p>}
    {note && <p className="changes-note" role="status">{note}</p>}
    {conflicts.length > 0 && onAsk && <button type="button" className="button sm outline"
      onClick={() => resolve(base)}>{tr("web.branch.resolve")}</button>}
    {dialog === "publish" && <PublishDialog sessionId={sessionId} state={state}
      close={() => { setDialog(null); reload(); }}
      done={(value) => { setDialog(null); setNote(""); opened(value); reload(); onChanged(); }} />}
    {dialog === "commit" && <CommitDialog sessionId={sessionId} title={title} count={uncommitted}
      close={() => setDialog(null)} commit={(message) => { setDialog(null); void push(message); }} />}
  </div>;
}

/** GitHub merges in spite of failed checks where nothing requires them; the page says how they went all the same. */
function mergeState({ merge, checks }: PullRequest): string {
  if (merge !== "ready") return merge;
  if (checks.some((check) => check.state === "failed")) return "failed";
  return checks.some((check) => check.state === "running") ? "running" : "ready";
}

function facts(state: BranchState, merged: boolean, tr: ReturnType<typeof useT>): string {
  if (merged) return tr("web.branch.merged");
  const parts = [
    state.commits ? tr(state.commits === 1 ? "web.branch.commit" : "web.branch.commits", { count: state.commits }) : "",
    state.remote && state.unpushed ? tr("web.branch.unpushed", { count: state.unpushed }) : "",
    state.behind ? tr("web.branch.behind") : "",
  ];
  return parts.filter(Boolean).join(" · ");
}

function BranchActions({
  state, disabled, finished, merged, worktree, mergeEntry, pushEntry, onCreate, onPush, onCommit, onMergeHere,
  onCleanUp,
}: {
  state: BranchState; disabled: boolean; finished: boolean; merged: boolean; worktree: boolean;
  mergeEntry: MenuEntry[]; pushEntry: MenuEntry[];
  onCreate: () => void; onPush: () => void; onCommit: () => void; onMergeHere: () => void; onCleanUp: () => void;
}) {
  const tr = useT();
  const button = (label: string, run: () => void, kind = "outline") =>
    <button type="button" className={`button sm ${kind}`} disabled={disabled} onClick={run}>{label}</button>;
  if (merged) return worktree ? button(tr("web.branch.clean_up"), onCleanUp, "primary") : null;
  if (finished && state.remote && state.uncommitted) return button(tr("web.branch.commit_push"), onCommit, "primary");
  // Nothing new to publish: on the main branch, or when the pull request already has everything.
  if (!state.base || finished) return pushEntry.length ? button(tr("web.branch.push", { count: state.unpushed ?? 0 }), onPush) : null;
  if (!state.commits && !state.uncommitted) return null;
  if (!state.remote) return mergeEntry.length ? button(tr("web.branch.merge_here", { base: state.base }), onMergeHere) : null;
  const more = [...pushEntry, ...mergeEntry];
  return <span className="branch-split">
    {button(tr("web.branch.create_pr"), onCreate, "primary")}
    {more.length > 0 && <MenuButton className="button sm primary" label={tr("web.branch.more")} items={more}
      disabled={disabled}><CaretDown size={11} weight="bold" /></MenuButton>}
  </span>;
}
