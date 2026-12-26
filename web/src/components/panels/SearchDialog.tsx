import { useEffect, useEffectEvent, useRef, useState, type KeyboardEvent } from "react";
import { Icon } from "../ui/Icon";
import { isImeComposing, trapTabKey, useRestoreFocus } from "../ui/keyboard";
import { Select } from "../ui/Select";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { SessionSummary } from "../../types";
import { resultEntry, useOwnEntries } from "./paletteEntries";
import type { SectionId } from "./settings/entries";
import { PanelNotice, noteOf, type Notice } from "./shared";

const NO_SESSIONS: SessionSummary[] = [];
const intoView = (row: HTMLButtonElement | null) => row?.scrollIntoView?.({ block: "nearest" });

export function SearchDialog({
  sessionId, projectId, close, openFile, openSession, openSettings, newSession,
  sessions = NO_SESSIONS, previewFiles = false,
}: {
  sessionId: string | null;
  projectId: string | null;
  close: () => void;
  openFile: (path: string) => void;
  openSession?: (sessionId: string) => void | Promise<void>;
  openSettings?: (section?: SectionId) => void;
  newSession?: () => void;
  /** The sessions of the list, offered before anything is typed. */
  sessions?: SessionSummary[];
  previewFiles?: boolean;
}) {
  const tr = useT();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("file");
  const [results, setResults] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<Notice>({ tone: "idle", text: "" });
  const [preview, setPreview] = useState<{ path: string; content: string } | null>(null);
  const [shown, setShown] = useState(false);
  const [chosen, setChosen] = useState(0);
  const generation = useRef(0);
  const paletteRef = useRef<HTMLDivElement>(null);
  const ownCountRef = useRef(0);
  useRestoreFocus();
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => setShown(true));
    return () => window.cancelAnimationFrame(frame);
  }, []);
  const typing = useRef<number | undefined>(undefined);
  useEffect(() => () => { generation.current += 1; }, []);
  const run = async () => {
    window.clearTimeout(typing.current);
    if (!query.trim()) { setNotice({ tone: "error", text: tr("web.panel.search_empty") }); return; }
    setNotice({ tone: "busy", text: tr("web.panel.searching") });
    const request = ++generation.current;
    setPreview(null);
    try {
      let found: Awaited<ReturnType<typeof api.search>> | null = null;
      if (sessionId) found = await api.search(sessionId, query.trim(), kind, projectId ?? undefined);
      else if (projectId) found = await api.workspaceSearch(projectId, query.trim(), kind);
      if (request !== generation.current) return;
      if (!found) { setNotice({ tone: "error", text: tr("web.panel.search_no_workspace") }); return; }
      setResults(found.results);
      const total = ownCountRef.current + found.results.length;
      setNotice({
        tone: "ok",
        text: total ? tr(total === 1 ? "web.panel.results_one" : "web.panel.results_many", { count: total })
          : tr("web.panel.no_matches"),
      });
    } catch (error) { if (request === generation.current) setNotice(noteOf(error)); }
  };
  const searchAfterTyping = useEffectEvent(() => run());
  useEffect(() => {
    ++generation.current;
    setResults([]); setChosen(0); setPreview(null); setNotice({ tone: "idle", text: "" });
    if (!query.trim()) return;
    typing.current = window.setTimeout(() => { searchAfterTyping().catch(() => undefined); }, 250);
    return () => window.clearTimeout(typing.current);
  }, [sessionId, projectId, query, kind]);
  const activate = async (item: Record<string, unknown>) => {
    if (item.kind === "task" && item.session_id && openSession) {
      try { await openSession(String(item.session_id)); }
      catch (error) { setNotice(noteOf(error)); }
      return;
    }
    if (!item.path) return;
    const path = String(item.path);
    if (!previewFiles) { openFile(path); return; }
    if (!projectId) return;
    const request = ++generation.current;
    setPreview(null);
    setNotice({ tone: "busy", text: tr("web.panel.loading_file") });
    try {
      const file = await api.workspaceFile(projectId, path);
      if (request !== generation.current) return;
      setPreview({ path, content: file.binary ? tr("web.panel.binary_file") : file.content });
      setNotice({ tone: "ok", text: "" });
    } catch (error) { if (request === generation.current) setNotice(noteOf(error)); }
  };
  const open = (id: string) => { Promise.resolve(openSession?.(id)).catch((error) => setNotice(noteOf(error))); };
  const own = useOwnEntries({
    query, sessions, current: sessionId, openSession: openSession && open, openSettings, newSession,
  });
  ownCountRef.current = own.reduce((sum, group) => sum + group.entries.length, 0);
  const found = results.map((item, index) => resultEntry(item, index, () => {
    activate(item).catch(() => undefined);
  }));
  const groups = found.length ? [...own, { title: tr(`web.panel.kind_${kind}`), entries: found }] : own;
  const entries = groups.flatMap((group) => group.entries);
  const picked = Math.min(chosen, entries.length - 1);
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.defaultPrevented || isImeComposing(event)) return;
    trapTabKey(paletteRef.current, event);
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); return; }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      if (entries.length) setChosen((picked + step + entries.length) % entries.length);
      return;
    }
    if (event.key === "Enter" && event.target instanceof HTMLInputElement) {
      if (entries.length) entries[picked].run();
      else run().catch(() => undefined);
    }
  };
  return <div className={`overlay palette-overlay${shown ? " show" : ""}`} role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) close(); }}>
    <div ref={paletteRef} className="palette" role="dialog" aria-modal="true" aria-labelledby="search-title"
      onKeyDown={onKeyDown}>
      <div className="pal-in">
        <Icon name="search" />
        <input autoFocus id="search-title" aria-label={tr("web.search")} value={query} onChange={(event) => setQuery(event.target.value)}
          placeholder={tr("web.search")} />
        <Select className="pal-kind" ariaLabel={tr("web.panel.search_kind")} value={kind} onChange={setKind}
          options={["file", "content", "task", "symbol"].map((value) => ({ value, label: tr(`web.panel.kind_${value}`) }))} />
      </div>
      <PanelNotice notice={notice} />
      <div className="pal-list change-list">
        {groups.map((group) => <section key={group.title} aria-label={group.title}>
          <div className="pal-h">{group.title}</div>
          {group.entries.map((entry) => <button type="button" key={entry.key} ref={entry === entries[picked] ? intoView : null}
            className={`pal-i${entry === entries[picked] ? " sel" : ""}`} onClick={entry.run}>
            {entry.icon}<span className="lbl">{entry.label}</span>
            {entry.detail && <span className="d">{entry.detail}</span>}
          </button>)}
        </section>)}
        {!entries.length && <p className="pal-empty">{tr(query.trim() ? "web.panel.no_matches" : "web.panel.search_empty")}</p>}
      </div>
      <div className="pal-foot">
        <span><kbd>↑↓</kbd>{tr("web.panel.choose")}</span>
        <span><kbd>↵</kbd>{tr("web.panel.open")}</span>
        <span><kbd>Esc</kbd>{tr("web.close")}</span>
      </div>
      {preview && <section className="palette-preview" aria-label={tr("web.panel.file_preview")}><h3>{preview.path}</h3><pre className="term-body">{preview.content || tr("web.empty_file")}</pre></section>}
    </div>
  </div>;
}
