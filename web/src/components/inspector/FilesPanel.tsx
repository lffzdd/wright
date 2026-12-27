import {
  ArrowClockwise, CaretDoubleUp, CaretLeft, CaretRight, Eye, EyeSlash, MagnifyingGlass, PencilSimple, X,
} from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { useT } from "../../i18n";
import { markRevealed } from "../ui/revealMark";
import { SegmentedControl } from "../ui/SegmentedControl";
import { isImeComposing } from "../ui/keyboard";
import { FilePreview } from "./FilePreview";
import { FilesSplit } from "./FilesSplit";
import { FileSearchResults, type SearchResults } from "./FileSearchResults";
import { SessionFileList } from "./SessionFileList";
import { FileIcon, TreeSkeleton } from "./fileIcons";
import {
  absolutePath, accessKind, CACHE_NAMES, chainOf, isCachePath, isWorkUse, sortEntries, treeKind, treeLetter,
  type AccessedFile, type TreeEntry,
} from "./filesModel";

export { isWorkUse };

// A reload keeps the previous entries on screen until the new listing arrives.
type Branch = { status: "loading"; entries?: TreeEntry[] }
  | { status: "error"; error: string }
  | { status: "ready"; entries: TreeEntry[] };

/** The refresh icon spins at least this long, so a fast reload still reads as one. */
const MIN_SPIN_MS = 500;

// Expanded folders per session, kept while the panel is open. Module scope so a
// switch away from a session and back restores the same tree.
const expandedBySession = new Map<string, string[]>();
const readFlag = (key: string) => { try { return localStorage.getItem(key) === "1"; } catch { return false; } };
const writeFlag = (key: string, value: boolean) => {
  try { localStorage.setItem(key, value ? "1" : "0"); } catch { /* storage unavailable */ }
};
const errorText = (error: unknown) => error instanceof Error ? error.message : String(error);
const indent = (depth: number) => 8 + depth * 14;
const rowClass = (...parts: Array<string | false | undefined>) => ["tree-row files-row", ...parts].filter(Boolean).join(" ");

export function FilesPanel({
  sessionKey, canReadFiles, historyOnly, accessedFiles, accessCounts, readTree, readFile, searchFiles, filePath,
  focusLine, openFile, onCloseFile, changes, openChanges, projectName, projectRoot, showCall, onReference, onKeep,
}: {
  sessionKey: string;
  canReadFiles: boolean;
  historyOnly: boolean;
  accessedFiles: AccessedFile[];
  accessCounts: Record<string, number>;
  readTree: (path: string) => Promise<{ entries: TreeEntry[] }>;
  readFile: (path: string) => Promise<{ content: string; binary?: boolean; picture?: string }>;
  searchFiles: (query: string) => Promise<Array<{ path: string }>>;
  filePath: string;
  /** Gives a file a tab of its own; a double click on its row asks for it too. */
  onKeep?: (path: string) => void;
  /** A line to scroll to and mark in the open file. */
  focusLine?: number;
  openFile: (path: string) => void;
  /** Closes the previewed file (may also return to the origin tab if jumped here). */
  onCloseFile?: () => void;
  /** Working-tree changes with their git status (M, A, D, ?? …). */
  changes: Array<{ path: string; status: string }>;
  openChanges: (path: string) => void;
  projectName: string;
  /** Absolute project directory; tooltips show full paths under it. */
  projectRoot?: string;
  /** Scrolls the conversation to a tool call. */
  showCall?: (callId: string) => void;
  /** Adds the open file as a composer @-reference. */
  onReference?: (path: string) => void;
}) {
  const tr = useT();
  const [branches, setBranches] = useState<Record<string, Branch>>({});
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [query, setQuery] = useState("");
  // The filter lives behind a button in the project header and stays open while it holds text.
  const [searchOpen, setSearchOpen] = useState(false);
  const searchButtonRef = useRef<HTMLButtonElement>(null);
  const [results, setResults] = useState<SearchResults | null>(null);
  const treeRef = useRef<HTMLDivElement>(null);
  const [showCache, setShowCacheState] = useState(() => readFlag("wright.files.showCache"));
  const setShowCache = (next: boolean) => { setShowCacheState(next); writeFlag("wright.files.showCache", next); };
  const [revealPath, setRevealPath] = useState<string | null>(null);
  const [returnFromReveal, setReturnFromReveal] = useState<{ mode: "search"; query: string } | { mode: "session" } | null>(null);
  const generation = useRef(0);
  const [spinning, setSpinning] = useState(false);
  // The header switches the body between the project tree and the files this session used.
  const [view, setView] = useState<"tree" | "session">("tree");
  const spinStarted = useRef(0);
  // Rapid second click on a file row pins it even if click 1 shifted the tree into a split.
  const lastRowClick = useRef<{ path: string; at: number } | null>(null);
  const pickFile = (path: string) => {
    const now = Date.now();
    const prev = lastRowClick.current;
    if (onKeep && prev && prev.path === path && now - prev.at < 400) {
      lastRowClick.current = null;
      onKeep(path);
      return;
    }
    lastRowClick.current = { path, at: now };
    openFile(path);
  };

  const changeStatus = useMemo(() => new Map(changes.map((item) => [item.path, item.status])), [changes]);

  const updateExpanded = useCallback((next: Set<string>) => {
    setExpanded(next);
    expandedBySession.set(sessionKey, [...next]);
  }, [sessionKey]);

  const load = useCallback((path: string) => {
    const owner = generation.current;
    setBranches((current) => {
      const previous = current[path];
      const entries = previous && "entries" in previous ? previous.entries : undefined;
      return { ...current, [path]: { status: "loading", entries } };
    });
    readTree(path).then((result) => {
      const entries = sortEntries(Array.isArray(result?.entries) ? result.entries : []);
      if (generation.current === owner) setBranches((current) => ({ ...current, [path]: { status: "ready", entries } }));
    }).catch((error) => {
      if (generation.current !== owner) return;
      setBranches((current) => ({ ...current, [path]: { status: "error", error: errorText(error) } }));
    });
  }, [readTree]);

  const prevSessionKey = useRef<string | null>(null);
  useEffect(() => {
    ++generation.current;
    const switched = prevSessionKey.current !== sessionKey;
    prevSessionKey.current = sessionKey;
    const saved = expandedBySession.get(sessionKey) ?? [];
    if (switched) {
      setBranches({}); setExpanded(new Set(saved)); setQuery(""); setSearchOpen(false); setResults(null);
      setRevealPath(null); setReturnFromReveal(null); setView("tree");
    }
    if (canReadFiles) { load(""); for (const path of saved) load(path); }
  }, [sessionKey, canReadFiles, load]);

  useEffect(() => {
    const needle = query.trim();
    if (!needle || !canReadFiles) { setResults(null); return; }
    let current = true;
    const timer = window.setTimeout(() => {
      searchFiles(needle)
        .then((found) => { if (current) setResults({ query: needle, paths: found.map((item) => item.path) }); })
        .catch((error) => { if (current) setResults({ query: needle, error: errorText(error) }); });
    }, 180);
    return () => { current = false; window.clearTimeout(timer); };
  }, [query, canReadFiles, searchFiles]);

  // After "show in tree", scroll to and mark the row once its folders have loaded.
  useEffect(() => {
    if (!revealPath || !treeRef.current) return;
    const rows = [...treeRef.current.querySelectorAll<HTMLElement>("[data-path]")];
    const row = rows.find((item) => item.dataset.path === revealPath);
    if (row) {
      row.scrollIntoView?.({ block: "center" });
      row.focus({ preventScroll: true });
      markRevealed(row);
      setRevealPath(null);
      return;
    }
    const pending = chainOf(revealPath, false)
      .some((path) => !branches[path] || branches[path].status === "loading");
    if (!pending) setRevealPath(null);
  }, [revealPath, branches, expanded, query]);

  const treeLoading = Object.values(branches).some((branch) => branch.status === "loading");
  useEffect(() => {
    if (!spinning || treeLoading) return;
    const left = Math.max(0, MIN_SPIN_MS - (Date.now() - spinStarted.current));
    const timer = window.setTimeout(() => setSpinning(false), left);
    return () => window.clearTimeout(timer);
  }, [spinning, treeLoading]);

  const toggle = (path: string) => {
    const next = new Set(expanded);
    if (next.has(path)) next.delete(path);
    else {
      next.add(path);
      if (!branches[path] || branches[path].status === "error") load(path);
    }
    updateExpanded(next);
  };
  const collapseAll = () => updateExpanded(new Set());
  const refresh = () => {
    ++generation.current;
    spinStarted.current = Date.now();
    setSpinning(true);
    for (const path of new Set(["", ...expanded, ...Object.keys(branches)])) load(path);
  };

  // Opens the folders above `path` in the tree, clears the search, and returns to the tree view.
  const reveal = (path: string, isDir: boolean) => {
    const chain = chainOf(path, isDir);
    const next = new Set(expanded);
    for (const folder of chain) {
      next.add(folder);
      if (!branches[folder] || branches[folder].status === "error") load(folder);
    }
    updateExpanded(next);
    if (query.trim()) setReturnFromReveal({ mode: "search", query });
    else if (view === "session") setReturnFromReveal({ mode: "session" });
    else setReturnFromReveal(null);
    setQuery(""); setResults(null); setSearchOpen(false); setView("tree");
    setRevealPath(path);
  };
  const goBackFromReveal = () => {
    if (!returnFromReveal) return;
    const target = returnFromReveal;
    setReturnFromReveal(null);
    if (target.mode === "search") { setQuery(target.query); setSearchOpen(true); }
    else setView("session");
  };

  const closeSearch = () => {
    setQuery(""); setSearchOpen(false);
    window.requestAnimationFrame(() => searchButtonRef.current?.focus());
  };
  // "/" or Cmd/Ctrl+F anywhere in the panel (outside a text field) opens the filter.
  const onPanelKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!canReadFiles || (event.target as HTMLElement).closest("input, textarea")) return;
    const find = (event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "f";
    if (!find && !(event.key === "/" && !event.metaKey && !event.ctrlKey && !event.altKey)) return;
    event.preventDefault();
    setSearchOpen(true);
  };

  // Arrow keys move through the tree; Enter and Space already click the focused row.
  const onTreeKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement;
    if (target.getAttribute("role") !== "treeitem") return;
    const items = [...event.currentTarget.querySelectorAll<HTMLElement>('[role="treeitem"]:not(:disabled)')];
    const index = items.indexOf(target);
    const level = Number(target.getAttribute("aria-level") ?? 1);
    const isDir = target.dataset.dir === "true";
    const open = target.getAttribute("aria-expanded") === "true";
    switch (event.key) {
      case "ArrowDown": items[index + 1]?.focus(); break;
      case "ArrowUp": items[index - 1]?.focus(); break;
      case "Home": items[0]?.focus(); break;
      case "End": items[items.length - 1]?.focus(); break;
      case "ArrowRight":
        if (isDir && !open) target.click();
        else if (isDir) items[index + 1]?.focus();
        break;
      case "ArrowLeft":
        if (isDir && open) target.click();
        else {
          for (let i = index - 1; i >= 0; i--) {
            if (Number(items[i].getAttribute("aria-level")) === level - 1) { items[i].focus(); break; }
          }
        }
        break;
      default: return;
    }
    event.preventDefault();
  };


  // Folders known from any loaded listing, so a grep over `src` reads as a folder, not a file.
  const dirPaths = new Set(Object.values(branches).flatMap((branch) => "entries" in branch
    ? (branch.entries ?? []).filter((entry) => entry.kind === "dir").map((entry) => entry.path)
    : []));
  // Latest first, as the conversation reads bottom-up from the current turn.
  const sessionFiles = [...accessedFiles].reverse()
    .filter((file) => isWorkUse(file) && (showCache || !isCachePath(file.path)));
  const sessionView = view === "session" && sessionFiles.length > 0;
  // How the session used each path: an edit outranks a read, as in the session list.
  const usedKinds = new Map<string, string>();
  for (const file of accessedFiles.filter(isWorkUse)) {
    if (usedKinds.get(file.path) !== "modified") usedKinds.set(file.path, accessKind(file).kind);
  }
  // Changed files under each folder, counted for the folder's badge.
  const changedDirs = new Map<string, number>();
  for (const path of changeStatus.keys()) {
    for (const dir of chainOf(path, false)) changedDirs.set(dir, (changedDirs.get(dir) ?? 0) + 1);
  }

  const tree = (path: string, depth: number): ReactNode => {
    const branch = branches[path];
    if (!branch || (branch.status === "loading" && !branch.entries)) return <TreeSkeleton depth={depth} label={tr("web.inspector_loading")} />;
    if (branch.status === "error") {
      return <p className="form-error files-tree-note" role="alert" style={{ marginLeft: indent(depth) }}>{branch.error}</p>;
    }
    const entries = (branch.entries ?? []).filter((entry) => showCache || !CACHE_NAMES.has(entry.name));
    if (!entries.length) {
      return <p className="empty-small files-tree-note" style={{ paddingLeft: indent(depth) }}>{tr("web.dir_empty")}</p>;
    }
    return entries.map((entry) => {
      const pad = { paddingLeft: indent(depth) };
      const shared = { "data-path": entry.path, role: "treeitem", "aria-level": depth + 1, style: pad,
        title: absolutePath(entry.path, projectRoot) };
      const marks = [entry.ignored && "files-ignored",
        filePath === entry.path && "sel"];
      if (entry.kind === "dir") {
        const open = expanded.has(entry.path);
        const changedCount = changedDirs.get(entry.path) ?? 0;
        return <div key={entry.path} role="none">
          <button type="button" {...shared} data-dir="true" aria-expanded={open} onClick={() => toggle(entry.path)}
            className={rowClass("files-dir", open && "open", changedCount > 0 && "has-changes", ...marks)}>
            <CaretRight size={12} className="chev ico" aria-hidden="true" />
            <span className="name">{entry.name}</span>
            {changedCount > 0
            && <span className="st files-dir-count" title={tr("web.files.dir_changed")}>{changedCount}</span>}
          </button>
          {/* The indent guide runs under this folder's caret. */}
          {open && <div role="group" className="files-group"
            style={{ "--files-guide": `${indent(depth) + 6}px` } as CSSProperties}>{tree(entry.path, depth + 1)}</div>}
        </div>;
      }
      const status = changeStatus.get(entry.path);
      const letter = status ? treeLetter(status) : "";
      const kind = status ? treeKind(status) : "";
      const used = usedKinds.get(entry.path);
      return <button key={entry.path} type="button" {...shared} className={rowClass(kind, ...marks)}
        aria-current={filePath === entry.path ? "true" : undefined}
        disabled={!canReadFiles} onClick={() => pickFile(entry.path)}>
        <span className="tree-slot" aria-hidden="true" />
        <FileIcon name={entry.name} />
        <span className="name">{entry.name}</span>
        {used && <span className={`incontext ${used}`}
          title={tr(used === "modified" ? "web.files.used_edit" : "web.files.used_read")}>
          {used === "modified" ? <PencilSimple size={11} aria-hidden="true" /> : <Eye size={11} aria-hidden="true" />}
        </span>}
        {letter && <span className="st">{letter}</span>}
      </button>;
    });
  };

  const searchPaths = results && "paths" in results
    ? results.paths.filter((path) => showCache || !isCachePath(path))
    : [];
  const searching = !!query.trim();
  const searchVisible = searchOpen || !!query;
  const body = () => {
    if (searching) {
      return <FileSearchResults results={results} paths={searchPaths} query={query} canRead={canReadFiles}
        projectRoot={projectRoot} openFile={openFile} reveal={reveal} />;
    }
    if (sessionView) {
      return <SessionFileList files={sessionFiles} dirPaths={dirPaths} accessCounts={accessCounts}
        canRead={canReadFiles} projectName={projectName} projectRoot={projectRoot} showCall={showCall}
        openFile={openFile} reveal={reveal} />;
    }
    return <section className="files-section" aria-label={tr("web.files.project")}>
      {canReadFiles && <div className="tree files-tree" role="tree" ref={treeRef} onKeyDown={onTreeKey}
        aria-label={tr("web.files.project")}>{tree("", 0)}</div>}
    </section>;
  };

  // The open file sits beside the tree (or under it when narrow), so both stay in view.
  const file = filePath ? <FilePreview path={filePath} canRead={canReadFiles} readFile={readFile} focusLine={focusLine}
    takesFocus={false} status={changeStatus.get(filePath)}
    usage={accessedFiles.find((item) => item.path === filePath && item.access !== "list")}
    showCall={showCall} onKeep={onKeep && (() => onKeep(filePath))}
    onClose={onCloseFile ?? (() => openFile(""))} openChanges={openChanges} onReference={onReference} /> : undefined;
  const browser = <>
    {historyOnly && !canReadFiles && <p className="hint">{tr("web.inspector_history_files")}</p>}
    <div className={`pane-head files-project-head${searchVisible ? " searching" : ""}`}>
      {searchVisible ? <label className="files-filter">
        <MagnifyingGlass size={13} aria-hidden="true" />
        <input type="search" autoFocus value={query} onChange={(event) => setQuery(event.target.value)} placeholder={tr("web.files.filter")} aria-label={tr("web.files.filter")}
          onKeyDown={(event) => {
            if (isImeComposing(event)) return;
            if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); closeSearch(); }
          }}
          onBlur={() => { if (!query) setSearchOpen(false); }} />
        <button type="button" className="files-filter-clear" onMouseDown={(event) => event.preventDefault()} onClick={closeSearch} aria-label={tr("web.files.clear_filter")} title={tr("web.files.clear_filter")}><X size={12} /></button>
      </label> : <>
        {sessionFiles.length > 0
          ? <SegmentedControl className="files-view-switch" value={sessionView ? "session" : "tree"} ariaLabel={tr("web.files.view")}
            onChange={(next) => { setReturnFromReveal(null); setView(next); }}
            options={[
              { value: "tree", label: projectName || tr("web.files.project"), title: tr("web.files.project") },
              { value: "session", label: `${tr("web.files.view.session")} ${sessionFiles.length}`, title: tr("web.files.session") },
            ]} />
          : <b className="files-project-name" title={projectName}>{projectName || tr("web.files.project")}</b>}
        {!sessionView && changes.length > 0 && <button type="button" className="text-button files-change-summary"
          onClick={() => openChanges(changes[0].path)} title={tr("web.files.view_diff")}>
          {tr("web.files.changed_count", { count: changes.length })}
        </button>}
      </>}
      <span className="grow" />
      <span className="files-head-actions">
        <button type="button" className={`files-cache-toggle${showCache ? " on" : ""}`} onClick={() => setShowCache(!showCache)} aria-pressed={showCache} aria-label={tr(showCache ? "web.files.hide_cache" : "web.files.show_cache")} data-tip={tr(showCache ? "web.files.hide_cache" : "web.files.show_cache")} data-tip-pos="bottom">{showCache ? <Eye size={13} /> : <EyeSlash size={13} />}</button>
        {!searchVisible && <button type="button" ref={searchButtonRef} className="icon-button" onClick={() => { setReturnFromReveal(null); setSearchOpen(true); }} disabled={!canReadFiles} aria-label={tr("web.files.filter")} data-tip={`${tr("web.files.filter")} (/)`} data-tip-pos="bottom"><MagnifyingGlass size={13} /></button>}
        <button type="button" className="icon-button" onClick={collapseAll} disabled={!canReadFiles || sessionView || expanded.size === 0} aria-label={tr("web.files.collapse_all")} data-tip={tr("web.files.collapse_all")} data-tip-pos="bottom"><CaretDoubleUp size={13} /></button>
        <button type="button" className="icon-button" onClick={refresh} disabled={!canReadFiles} aria-busy={spinning} aria-label={tr("web.files.refresh")} data-tip={tr("web.files.refresh")} data-tip-pos="bottom"><ArrowClockwise size={13} className={spinning ? "files-spin" : undefined} /></button>
      </span>
    </div>
    {returnFromReveal && !searchVisible && !sessionView && <div className="files-reveal-return">
      <button type="button" className="text-button" onClick={goBackFromReveal}>
        <CaretLeft size={12} aria-hidden="true" />
        <span>{tr(returnFromReveal.mode === "search" ? "web.files.back_to_search" : "web.files.back_to_session")}</span>
      </button>
    </div>}
    {body()}
  </>;
  return <div className={`files-panel${file ? " has-file" : ""}`} onKeyDown={onPanelKey}
    onDoubleClick={(event) => {
      const row = (event.target as HTMLElement).closest<HTMLElement>("[data-path]:not([data-dir]):not(:disabled)");
      if (row?.dataset.path) onKeep?.(row.dataset.path);
    }}>
    <FilesSplit browser={browser} file={file} />
  </div>;
}
