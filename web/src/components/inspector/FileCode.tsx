import { CaretDown, CaretUp, Copy, Quotes, X } from "@phosphor-icons/react";
import { useState } from "react";
import { copyText } from "../../app/browser";
import { useT } from "../../i18n";
import { CodeView, type LineRange } from "../code/CodeView";
import { languageForPath } from "../code/highlight";

/** Lines drawn at a time, to keep the panel responsive. */
const PAGE_LINES = 4000;
const pageOf = (line: number) => Math.floor((line - 1) / PAGE_LINES);

/** A file's source. Its line numbers select lines, to be copied or named in a message. */
export function FileCode({ path, text, focusLine, wrap, onCite }: {
  path: string; text: string; focusLine?: number; wrap: boolean; onCite?: (lines: string) => void;
}) {
  const tr = useT();
  const lines = text.replace(/\n$/, "").split("\n");
  const pages = Math.ceil(lines.length / PAGE_LINES);
  const focus = focusLine && focusLine <= lines.length ? focusLine : undefined;
  const [turned, setTurned] = useState<{ focus?: number; page: number }>({ page: 0 });
  const wanted = turned.focus === focus ? turned.page : pageOf(focus ?? 1);
  const page = Math.min(wanted, pages - 1);
  const turn = (to: number) => setTurned({ focus, page: to });
  const [marked, setMarked] = useState<LineRange | null>(null);
  const start = page * PAGE_LINES;
  const shown = lines.slice(start, start + PAGE_LINES);
  const mark = (line: number, extend: boolean) => setMarked((before) => {
    if (extend && before) return { from: Math.min(before.from, line), to: Math.max(before.to, line) };
    return before?.from === line && before.to === line ? null : { from: line, to: line };
  });
  const range = marked && marked.from <= lines.length
    ? { from: marked.from, to: Math.min(marked.to, lines.length) } : undefined;
  const name = range && (range.from === range.to ? String(range.from) : `${range.from}-${range.to}`);
  return <>
    {/* One scroll box per page: a new page starts at its top. */}
    <div key={page} className="file-view-code"><CodeView variant="panel" wrap={wrap} lang={languageForPath(path)}
      label={path} focusLine={focus} marked={range} onNumber={mark}
      lines={shown.map((line, index) => ({ num: start + index + 1, text: line }))} /></div>
    {range && <div className="file-lines-bar" role="toolbar" aria-label={tr("web.files.lines", { lines: name! })}>
      <span className="grow">{tr("web.files.lines", { lines: name! })}</span>
      {onCite && <button type="button" className="text-button" onClick={() => { onCite(name!); setMarked(null); }}>
        <Quotes size={13} weight="fill" aria-hidden="true" />{tr("web.files.cite_lines")}</button>}
      <button type="button" className="text-button" onClick={() => {
        copyText(lines.slice(range.from - 1, range.to).join("\n")).then(() => setMarked(null)).catch(() => undefined);
      }}><Copy size={13} aria-hidden="true" />{tr("web.copy")}</button>
      <button type="button" className="icon-button sm" onClick={() => setMarked(null)} aria-label={tr("web.close")}>
        <X size={13} aria-hidden="true" /></button>
    </div>}
    {pages > 1 && <div className="file-pages">
      <span className="grow">{tr("web.files.page", { from: start + 1, to: start + shown.length, total: lines.length })}</span>
      <button type="button" className="icon-button sm" disabled={page === 0} onClick={() => turn(page - 1)}
        aria-label={tr("web.files.page_before")} data-tip={tr("web.files.page_before")}>
        <CaretUp size={13} aria-hidden="true" /></button>
      <button type="button" className="icon-button sm" disabled={page === pages - 1} onClick={() => turn(page + 1)}
        aria-label={tr("web.files.page_after")} data-tip={tr("web.files.page_after")}>
        <CaretDown size={13} aria-hidden="true" /></button>
    </div>}
  </>;
}
