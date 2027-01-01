import {
  ArrowClockwise, ArrowCounterClockwise, ArrowsInLineVertical, ArrowsOutLineVertical,
  CaretLeft, CaretRight, Check, Eye, Info, Minus, Plus,
} from "@phosphor-icons/react";
import { confirmDialog } from "../ui/dialogs";
import { useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../../api";
import { OpenInEditor } from "../code/OpenInEditor";
import { DiffViewer, type DiffFeedbackLine } from "../code/DiffViewer";
import { useT } from "../../i18n";
import { SegmentedControl } from "../ui/SegmentedControl";
import type { ChangeAction, ChangePatch, ChangesSummary, GitChangeScope, ViewState } from "../../types";
import { ChangeFold } from "./ChangeFold";
import { DrawWhenNear } from "./DrawWhenNear";
import { undoQuestion } from "./undoQuestion";
import { ChangeFeedbackForm } from "./ChangeFeedbackForm";
import { BranchBar, type Ask } from "./branch/BranchBar";
import { useReviewWalk } from "../review/useReviewWalk";
import { useWake } from "./wake";
import { CommitBar } from "./CommitBar";
import { RowStats } from "./RowStats";
import { layoutRows } from "./changeTree";
import { diffLines, firstLine, kindLetter, splitPath, sumStats, type Group, type Row } from "./changeRows";
import {
  errorText, gitGroups, groupsOf, keyOf, sameFile, useChangeListing, type ChangeView, type PatchState, type Selection,
} from "./useChangeListing";

const views: ChangeView[] = ["git", "turn", "session", "branch"];
const emptyText: Record<ChangeView, string> = { git: "working", turn: "turn", session: "session", branch: "branch" };
/** Past this many files, "expand all" would fire too many diff requests at once. */
const EXPAND_ALL_LIMIT = 30;

export function ChangesPanel({
  sessionId, state, uncommitted = null, onChanged, onWorkingChanges, onFeedback, focus, onOpenFile, back,
}: {
  sessionId: string;
  /** A file to open once the listing has it; a new request reopens it. */
  focus?: { path: string; request: number } | null;
  state: ViewState;
  /** The header's count of the same files, while the panel is on screen; the list follows it when it changes. */
  uncommitted?: number | null;
  /** The header's count is out of date: the list differs from it, or an action here changed files. */
  onChanged?: () => void;
  onWorkingChanges?: (changes: ChangesSummary["changes"]) => void;
  onFeedback?: Ask;
  onOpenFile?: (path: string) => void;
  /** Contextual return link when jumped here from a file preview. */
  back?: { label: string; onClick: () => void };
}) {
  const tr = useT();
  const wake = useWake();
  const [view, setView] = useState<ChangeView>("git");
  const [actionPending, setActionPending] = useState(false);
  const [note, setNote] = useState("");
  const [commitMessage, setCommitMessage] = useState("");
  const [feedback, setFeedback] = useState<{ group: Group; path: string; line?: DiffFeedbackLine } | null>(null);
  const workingRef = useRef(onWorkingChanges);
  workingRef.current = onWorkingChanges;
  const sessionBusy = state.connection !== "connected" || ["running", "queued", "waiting_for_input", "cancelling"].includes(state.session.execution ?? state.session.status);
  const {
    owned, loading, error, expanded, setExpanded, patches, generation, reload,
  } = useChangeListing({ sessionId, view, sessionBusy, onListed: (changes, isGit) => {
    workingRef.current?.(changes);
    if (isGit && uncommitted !== null && changes.length !== uncommitted) onChanged?.();
  } });

  useEffect(() => { setCommitMessage(""); }, [sessionId]);
  // "Added to the draft" is over once the draft is on its way.
  useEffect(() => { if (sessionBusy) setNote(""); }, [sessionBusy]);
  useEffect(() => { setNote(""); setActionPending(false); setFeedback(null); }, [sessionId, view]);

  // The header's number moved, so the working tree did. Compared once per change: the two may differ for good.
  const followCount = useEffectEvent(() => {
    if (uncommitted === null || view !== "git" || loading || actionPending || !owned || fileCount === uncommitted) return;
    reload();
  });
  useEffect(() => followCount(), [uncommitted]);

  const isOpen = (selection: Selection) => expanded.some(sameFile(selection));
  const toggleOpen = (selection: Selection) => {
    setExpanded((open) => isOpen(selection)
      ? open.filter((item) => !sameFile(selection)(item))
      : [...open, selection]);
    if (feedback && feedback.group === selection.group && feedback.path === selection.path) setFeedback(null);
  };

  const handledFocus = useRef(0);
  useEffect(() => {
    if (!focus || handledFocus.current === focus.request) return;
    if (view !== "git") { setView("git"); return; }
    if (owned?.view !== "git") return;
    handledFocus.current = focus.request;
    const group = gitGroups.find((item) => owned.groups[item]?.rows.some((row) => row.path === focus.path));
    if (!group) return;
    const selection = { group, path: focus.path };
    setExpanded((open) => open.some(sameFile(selection)) ? open : [...open, selection]);
    setFocusTarget(keyOf(selection));
  }, [focus, view, owned, setExpanded]);
  // Bring a file opened from elsewhere into view once its row is rendered.
  const [focusTarget, setFocusTarget] = useState<string | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!focusTarget) return;
    const row = [...(panelRef.current?.querySelectorAll<HTMLElement>("[data-change-key]") ?? [])].find((item) => item.dataset.changeKey === focusTarget);
    if (row) { row.scrollIntoView?.({ block: "start" }); setFocusTarget(null); }
  }, [focusTarget, owned]);
  // File heads stick under the panel header, whatever height it wraps to.
  const topRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const top = topRef.current, panel = panelRef.current;
    if (!top || !panel) return;
    const apply = () => {
      panel.style.setProperty("--changes-top", `${top.offsetHeight}px`);
      panel.style.setProperty("--changes-width", `${panel.clientWidth}px`);
    };
    apply();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(apply);
    observer.observe(top);
    return () => observer.disconnect();
  }, []);

  const groupsShown = groupsOf(view);
  const rowsOf = (group: Group) => owned?.groups[group]?.rows ?? [];
  const allRows = groupsShown.flatMap(rowsOf);
  const openFile = (path: string) => {
    // A file that is partly staged shows its findings in the part that is not.
    const group = [...groupsShown].reverse().find((item) => rowsOf(item).some((row) => row.path === path));
    if (group && !isOpen({ group, path })) setExpanded((open) => [...open, { group, path }]);
  };
  const review = useReviewWalk({
    sessionId, state, view, listed: !loading && (owned || error) ? allRows.map((row) => row.path) : null,
    onLook: setView, onOpen: openFile, onFile: onOpenFile,
    onAsk: onFeedback,
  });
  const revisionOf = (group: Group) => owned?.groups[group]?.revision;
  const fileCount = new Set(allRows.map((row) => row.path)).size;
  const patchOf = (selection: Selection) => patches[keyOf(selection)];
  const staleOf = (selection: Selection) => {
    const value = patchOf(selection)?.value;
    return !!value?.revision && !!revisionOf(selection.group) && value.revision !== revisionOf(selection.group);
  };
  const runtimeBusy = sessionBusy;
  const blocked = (group: Group) => actionPending || runtimeBusy || loading || !!error || !revisionOf(group);
  const stats = useMemo(() => sumStats(allRows), [allRows]);
  const canUndo = (row: Row) => row.review?.can_revert === true;
  const canStage = (row: Row) => row.capabilities?.stage ?? true;
  const canUnstage = (row: Row) => row.capabilities?.unstage ?? true;
  const canDiscard = (row: Row) => row.capabilities?.discard ?? true;
  const checks: Partial<Record<ChangeAction | "undo", (row: Row) => boolean>> = {
    undo: canUndo, stage: canStage, unstage: canUnstage,
  };
  const allowed = (action: ChangeAction | "undo") => checks[action] ?? canDiscard;
  const pathsFor = (group: Group, targets: Row[]) => [...new Set(targets.flatMap((row) => group === "session" && row.review?.rename_with ? [row.path, row.review.rename_with] : [row.path]))];
  const targetsFor = (group: Group, action: ChangeAction | "undo") => rowsOf(group).filter(allowed(action));
  const bulkBlocked = (group: Group, action: ChangeAction) => rowsOf(group).some((row) => !allowed(action)(row));
  const unavailableUndo = rowsOf("session").length - targetsFor("session", "undo").length;
  const partial = (row: Row) => rowsOf("staged").some((other) => other.path === row.path) && rowsOf("unstaged").some((other) => other.path === row.path);
  const rowState = (row: Row) => row.review?.state
    ? tr(`web.changes.state.${row.review.committed ? "committed" : row.review.state}`)
    : [row.untracked ? tr("web.changes.new_badge") : "", partial(row) ? tr("web.changes.partial_badge") : ""].filter(Boolean).join(" · ");

  const act = async (action: ChangeAction | "undo", group: Group, targets: Row[], hunk?: number) => {
    const revision = revisionOf(group);
    // A hunk action needs the diff it was picked from, still current.
    const first = targets[0] && { group, path: targets[0].path };
    const hunkReady = hunk === undefined || (!!first && !staleOf(first) && !!patchOf(first)?.value);
    if (blocked(group) || !hunkReady || !revision) return;
    const paths = pathsFor(group, targets);
    if (action !== "commit" && !paths.length) return;
    // Taken before any confirmation: the user may switch sessions while a dialog is open.
    const owner = generation.current;
    if (action === "discard" || action === "undo") {
      const key = hunk === undefined ? "web.changes.discard_confirm.unstaged" : "web.changes.discard_hunk_confirm";
      const question = action === "undo" ? undoQuestion(targets, paths, tr)
        : { title: tr(key, { paths: paths.join(", ") }) };
      if (!await confirmDialog({ ...question, danger: true })) return;
    }
    if (action === "commit" && (!commitMessage.trim() || !await confirmDialog({ title: tr("web.changes.commit_confirm", { message: commitMessage.trim() }) }))) return;
    if (generation.current !== owner) return;
    setActionPending(true); setNote("");
    try {
      await wake();
      const result = action === "undo"
        ? await api.reviewAction(sessionId, "revert", paths, revision)
        : await api.changeAction(sessionId, { action, scope: group as GitChangeScope, paths, expected_revision: revision, hunk, message: action === "commit" ? commitMessage.trim() : undefined, confirm: action === "discard" || action === "commit" });
      if (generation.current !== owner) return;
      if (!result.applied) {
        setNote(result.error || result.results?.filter((item) => item.result !== "applied").map((item) => `${item.path}: ${item.state ?? ""} ${item.reason ?? item.result ?? ""}`.trim()).join("; ") || tr("web.changes.action_failed"));
      } else {
        setNote(tr(action === "commit" ? "web.changes.commit_done" : "web.changes.action_done"));
        if (action === "commit") setCommitMessage("");
        // The Git view compares its new list with the header itself.
        if (action === "undo" || uncommitted === null) onChanged?.();
      }
      reload();
    } catch (reason) {
      if (generation.current === owner) { setNote(errorText(reason)); reload(); }
    } finally { if (generation.current === owner) setActionPending(false); }
  };

  const hunkActionsFor = (group: Group, row: Row, patch: ChangePatch | undefined, stale: boolean) => {
    const supported = group !== "session" && !row.old_path && !!patch && !patch.binary && !patch.truncated && row.capabilities?.hunk === true;
    if (!supported) return undefined;
    return (hunk: number) => <>
      <button type="button" className="text-button" disabled={blocked(group) || stale} onClick={() => void act(group === "staged" ? "unstage" : "stage", group, [row], hunk)}>{tr(group === "staged" ? "web.changes.unstage_hunk" : "web.changes.stage_hunk")}</button>
      {group === "unstaged" && <button type="button" className="text-button changes-danger" disabled={blocked(group) || stale} onClick={() => void act("discard", group, [row], hunk)}>{tr("web.changes.discard_hunk")}</button>}
    </>;
  };

  const groupLabel = (group: Group) => tr(`web.changes.scope.${group}`);
  const feedbackForm = (group: Group, path: string) => {
    if (!feedback || feedback.group !== group || feedback.path !== path || !onFeedback) return null;
    const line = feedback.line;
    const submit = (text: string) => { onFeedback(text); setFeedback(null); setNote(tr("web.changes.feedback_added")); };
    return <ChangeFeedbackForm key={`${line?.side}:${line?.oldLine}:${line?.newLine}`} path={path} line={line}
      scope={groupLabel(group)} onSubmit={submit} onCancel={() => setFeedback(null)} />;
  };

  const diffContent = (group: Group, row: Row, entry: PatchState | undefined, stale: boolean) => {
    if (entry?.error) return <p className="form-error" role="alert">{entry.error}</p>;
    const patch = entry?.value;
    if (!patch) return <p className="hint" role="status">{tr("web.inspector_loading")}</p>;
    if (patch.binary) return <p className="hint">{tr("web.changes.binary")}</p>;
    if (patch.truncated) return <p className="hint">{tr("web.changes.large")}</p>;
    if (patch.unavailable) return <p className="hint">{tr("web.changes.unavailable")}</p>;
    const onLineFeedback = onFeedback
      ? (line: DiffFeedbackLine) => setFeedback({ group, path: row.path, line })
      : undefined;
    const notes = group === "staged" && partial(row) ? null : review.notesFor(row.path, patch.patch);
    // A note of the review scrolls to itself, so its diff has to be there.
    return <>{notes?.above}
      <DrawWhenNear lines={diffLines(patch.patch)} now={Boolean(notes?.under)}>
        <DiffViewer embedded renderNotes={notes?.under} patch={patch.patch} filename={row.path}
      renderHunkActions={hunkActionsFor(group, row, patch, stale)} onLineFeedback={onLineFeedback} />
      </DrawWhenNear></>;
  };

  const diffBody = (group: Group, row: Row) => {
    const selection = { group, path: row.path };
    const entry = patchOf(selection);
    const patch = entry?.value;
    const stale = staleOf(selection);
    return <>
      {row.reason && <p className="hint">{row.reason}</p>}
      {diffContent(group, row, entry, stale)}
      {patch?.reason && <p className="hint">{patch.reason}</p>}
      {stale && <p className="form-error" role="alert">{tr("web.changes.diff_changed")}</p>}
      {feedbackForm(group, row.path)}
    </>;
  };

  const bulkButton = (group: Group, action: ChangeAction, label: string, danger = false) => <button type="button" className={`button sm${danger ? " ghost changes-danger changes-bulk-danger" : " outline"}`} disabled={blocked(group) || bulkBlocked(group, action) || !targetsFor(group, action).length} title={bulkBlocked(group, action) ? tr("web.changes.bulk_unavailable") : undefined} onClick={() => void act(action, group, targetsFor(group, action))}>{label}</button>;
  const groupActions = (group: Group) => {
    if (group === "turn" || group === "branch") return null;
    if (group === "staged") return bulkButton(group, "unstage", tr("web.changes.unstage_all"));
    if (group === "unstaged") {
      return <>
        {bulkButton(group, "discard", tr("web.changes.discard_all"), true)}
        {bulkButton(group, "stage", tr("web.changes.stage_all"))}
      </>;
    }
    const undoable = targetsFor(group, "undo");
    return <button type="button" className="button sm ghost" disabled={blocked(group) || !undoable.length}
      onClick={() => void act("undo", group, undoable)}>{tr("web.changes.undo_count", { count: undoable.length })}</button>;
  };
  const groupBlockedHint = (group: Group) => group === "staged" ? bulkBlocked(group, "unstage") : group === "unstaged" && (bulkBlocked(group, "stage") || bulkBlocked(group, "discard"));

  // Under a directory header the row shows the file name only.
  const fileRow = (group: Group, row: Row, showDir = true) => {
    const selection = { group, path: row.path };
    const badge = rowState(row);
    const [fullDir, name] = splitPath(row.path);
    const dir = showDir ? fullDir : "";
    const letter = kindLetter(row.status);
    const active = isOpen(selection);
    const rowBusy = blocked(group);
    const iconAction = (label: string, enabled: boolean, run: () => void, glyph: ReactNode) =>
      <button type="button" className="icon-button sm" aria-label={`${label} ${row.path}`} title={row.reason || label} disabled={rowBusy || !enabled} onClick={() => void run()}>{glyph}</button>;
    const rowActions = <>
      {onOpenFile && <button type="button" className="icon-button sm" aria-label={tr("web.changes.view_file")} title={tr("web.changes.view_file")} onClick={() => onOpenFile(row.path)}><Eye size={14} /></button>}
      {letter !== "D" && <OpenInEditor path={row.path} line={firstLine(patchOf(selection)?.value?.patch)} />}
      {group === "session"
        && iconAction(tr("web.changes.undo"), canUndo(row), () => act("undo", group, [row]), <ArrowCounterClockwise size={14} />)}
      {group === "staged"
        && iconAction(tr("web.changes.unstage"), canUnstage(row), () => act("unstage", group, [row]), <Minus size={14} />)}
      {group === "unstaged" && <>
        {iconAction(tr("web.changes.discard"), canDiscard(row), () => act("discard", group, [row]),
          <ArrowCounterClockwise size={14} />)}
        {iconAction(tr("web.changes.stage"), canStage(row), () => act("stage", group, [row]), <Plus size={14} />)}
      </>}
    </>;
    const fileLabel = [`${letter} ${row.old_path ? `${row.old_path} → ` : ""}${row.path}`, badge, row.binary ? "BIN" : `+${row.additions ?? 0} −${row.deletions ?? 0}`].filter(Boolean).join(", ");
    const toggle = () => toggleOpen(selection);
    return <div className={`diff-file changes-file-item${active ? "" : " is-collapsed"}`} key={`${group}:${row.path}`} data-change-key={keyOf(selection)}>
      <div className={`diff-file-head changes-file-head changes-file${active ? " selected" : ""}`} role="button" tabIndex={0} aria-pressed={active} aria-label={fileLabel}
        onClick={(event) => { if ((event.target as HTMLElement).closest(".diff-actions")) return; toggle(); }}
        onKeyDown={(event) => { if (event.target !== event.currentTarget) return; if (event.key === "Enter" || event.key === " ") { event.preventDefault(); toggle(); } }}>
        <CaretRight className="chev" size={14} aria-hidden="true" />
        <span className={`badge ${letter} changes-kind kind-${letter}`} title={row.status}>{letter}</span>
        <span className="path changes-file-path" title={row.old_path ? `${row.old_path} → ${row.path}` : row.path}>
          <b>{name}</b><span className="changes-file-dir">{dir}</span>
        </span>
        {(badge || row.old_path) && <span className="changes-file-meta">{row.old_path && <small>{row.old_path} →</small>}{badge && <small className="changes-file-state">{badge}</small>}</span>}
        <span className="diff-stat changes-file-stats"><RowStats row={row} /></span>
        <span className="diff-actions">{rowActions}</span>
      </div>
      {/* The diff opens under its row, so a long list never pushes it out of view. */}
      {active && <section className="changes-detail" aria-label={tr("web.changes.selected_file")}>{diffBody(group, row)}</section>}
    </div>;
  };

  // With a single non-empty group its bulk actions sit in the panel header, as one review list.
  const filledGroups = groupsShown.filter((group) => rowsOf(group).length > 0);
  const soloGroup = filledGroups.length === 1 ? filledGroups[0] : null;
  const groupSection = (group: Group) => {
    const rows = rowsOf(group);
    if (!rows.length) return null;
    return <section className="changes-group" key={group} aria-label={groupLabel(group)}>
      {group !== soloGroup && <div className="changes-group-head">
        <span className="changes-group-title">{groupLabel(group)}<small>{rows.length}</small></span>
        <span className="grow" />
        <div className="changes-actions">{groupActions(group)}</div>
      </div>}
      {group !== soloGroup && group === "session" && unavailableUndo > 0 && <p className="hint">{tr("web.changes.undo_unavailable", { count: unavailableUndo })}</p>}
      {group !== soloGroup && groupBlockedHint(group) && <p className="hint">{tr("web.changes.bulk_unavailable")}</p>}
      {groupRows(group, rows)}
    </section>;
  };
  const groupRows = (group: Group, rows: Row[]) => {
    const entries = layoutRows(rows);
    if (!entries.length) return null;
    return <div className="changes-file-list">{entries.map((entry) => entry.kind === "file"
      ? fileRow(group, entry.row)
      : <ChangeFold key={entry.dir} className="changes-dir" open
        title={<><bdi>{entry.dir}</bdi><small>{entry.rows.length}</small></>}>
        {entry.rows.map((row) => fileRow(group, row, false))}</ChangeFold>)}</div>;
  };

  const allOpen = allRows.length > 0
    && allRows.every((row) => groupsShown.some((group) => isOpen({ group, path: row.path })));
  const collapseOnly = allOpen || allRows.length > EXPAND_ALL_LIMIT;
  const expandLabel = tr(collapseOnly ? "web.changes.collapse_all" : "web.changes.expand_all");
  const toggleAll = () => setExpanded(collapseOnly ? []
    : groupsShown.flatMap((group) => rowsOf(group).map((row) => ({ group, path: row.path }))));
  const showSummary = !!owned && !error && owned.git !== false && allRows.length > 0;

  return <div className="changes-panel" ref={panelRef}>
    <div className="changes-top" ref={topRef}>
      {back && <div className="changes-return">
        <button type="button" className="text-button" onClick={back.onClick}>
          <CaretLeft size={12} aria-hidden="true" /><span>{back.label}</span>
        </button>
      </div>}
      <div className="changes-toolbar">
        <SegmentedControl className="changes-view-switch" value={view} ariaLabel={tr("web.changes.scope")}
          describedBy={`changes-scope-help-${sessionId}`} disabled={actionPending}
          options={views.map((value) => ({ value, label: tr(`web.changes.view.${value}`), title: tr(`web.changes.help.${value}`) }))}
          onChange={setView} />
        <div className="changes-toolbar-actions">
          <span className="changes-scope-info" title={tr(`web.changes.help.${view}`)} aria-hidden="true"><Info size={14} /></span>
          {allRows.length > 0 && (allRows.length <= EXPAND_ALL_LIMIT || expanded.length > 0) && <button type="button"
            className="icon-button sm" onClick={toggleAll} aria-label={expandLabel} title={expandLabel}>
            {collapseOnly ? <ArrowsInLineVertical size={14} /> : <ArrowsOutLineVertical size={14} />}</button>}
          <button type="button" className="icon-button sm" aria-label={tr("web.changes.refresh")} title={tr("web.changes.refresh")} disabled={loading || actionPending} aria-busy={loading} onClick={() => reload()}><ArrowClockwise size={14} className={loading ? "is-spinning" : undefined} /></button>
        </div>
      </div>
      {showSummary && <div className="changes-summary pane-head">
        <b>{tr(fileCount === 1 ? "web.changes.count_one" : "web.changes.count", { count: fileCount })}</b>
        <span className="diff-stat"><span className="add stat-add">+{stats.add}</span><span className="del stat-del">−{stats.del}</span></span>
        {view === "branch" && owned.baseline && <small className="changes-baseline">
          {owned.baseline === "HEAD" ? tr("web.changes.compared_with_last")
            : tr("web.changes.compared_with", { name: owned.baseline })}</small>}
        <span className="grow" />
        {soloGroup && <div className="changes-actions">{groupActions(soloGroup)}</div>}
      </div>}
      {review.bar}
    </div>
    <BranchBar key={sessionId} sessionId={sessionId} busy={sessionBusy}
      worktree={state.session.environment === "worktree"} changed={owned} onChanged={() => { reload(); onChanged?.(); }}
      onAsk={onFeedback} />
    {review.elsewhere}
    {/* What the scope covers is reference, not news: a tooltip for sight, a description for screen readers. */}
    <p className="sr-only" id={`changes-scope-help-${sessionId}`}>{tr(`web.changes.help.${view}`)}</p>
    {runtimeBusy && <p className="hint">{tr("web.changes.busy")}</p>}
    {loading && !owned && <p className="hint" role="status">{tr("web.inspector_loading")}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
    {note && <p className="changes-note" role="status">{note}</p>}
    {owned?.git === false && <p className="hint">{tr("web.changes.no_git")}</p>}
    {!loading && owned && !error && owned.git !== false && !allRows.length && <div className="pane-empty"><Check size={26} aria-hidden="true" /><p className="empty-small">{tr(`web.changes.empty.${emptyText[view]}`)}</p></div>}
    {soloGroup === "session" && unavailableUndo > 0 && <p className="hint">{tr("web.changes.undo_unavailable", { count: unavailableUndo })}</p>}
    {soloGroup && groupBlockedHint(soloGroup) && <p className="hint">{tr("web.changes.bulk_unavailable")}</p>}
    {owned?.git !== false && groupsShown.map(groupSection)}
    {view === "git" && rowsOf("staged").length > 0 && <CommitBar id={`changes-commit-${sessionId}`}
      count={rowsOf("staged").length} message={commitMessage} onMessage={setCommitMessage}
      pending={actionPending} blocked={blocked("staged")}
      onCommit={() => void act("commit", "staged", rowsOf("staged"))} />}
  </div>;
}
