import { useEffect, useRef, useState } from "react";
import { getLocale, useT } from "../../../i18n";
import { Icon } from "../../ui/Icon";
import { isImeComposing, trapTabKey, useRestoreFocus } from "../../ui/keyboard";
import type { ImportItem, ImportPreview } from "./importing";

/** What would be taken over, by kind, with a tick for each kind and each thing in it. */
export function ImportDialog({ preview, take, close }: {
  preview: ImportPreview; take: (chosen: string[]) => Promise<void>; close: () => void;
}) {
  const tr = useT();
  const box = useRef<HTMLElement>(null);
  useRestoreFocus();
  const fresh = preview.items.filter((item) => !item.present);
  const [chosen, setChosen] = useState<ReadonlySet<string>>(() => new Set(fresh.map((item) => item.id)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const kinds = [...new Set(fresh.map((item) => item.kind))];
  const present = preview.items.length - fresh.length;

  const tick = (items: ImportItem[], on: boolean) => setChosen((now) => {
    const next = new Set(now);
    for (const item of items) {
      if (on) next.add(item.id);
      else next.delete(item.id);
    }
    return next;
  });
  const start = async () => {
    setBusy(true);
    setError("");
    try {
      await take([...chosen]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setBusy(false);
    }
  };
  return <div className="small-dialog-backdrop" onPointerDown={(event) => { if (event.target === event.currentTarget && !busy) close(); }}>
    <section ref={box} className="small-dialog plugin-dialog import-dialog" role="dialog" aria-modal="true" aria-labelledby="import-title"
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        trapTabKey(box.current, event);
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); if (!busy) close(); }
      }}>
      <header><h2 id="import-title">{tr("web.import.from", { name: preview.name })}</h2></header>
      <div className="plugin-dialog-body">
        {!fresh.length && <p className="hint">{tr("web.import.nothing_new")}</p>}
        {kinds.map((kind) => <ImportKind key={kind} kind={kind} items={fresh.filter((item) => item.kind === kind)}
          chosen={chosen} tick={tick} />)}
        {present > 0 && fresh.length > 0 && <p className="hint">{tr("web.import.present", { count: present })}</p>}
        {preview.left_out.length > 0 && <details className="import-left">
          <summary>{tr("web.import.left_out", { count: preview.left_out.length })}</summary>
          <ul>{preview.left_out.map((item) => <li key={`${item.what}:${item.reason}:${item.detail}`}>
            <b title={item.detail || undefined}>{item.what}</b>
            <span>{tr(`web.import.left.${item.reason}`)}</span>
          </li>)}</ul>
        </details>}
      </div>
      {error && <p className="settings-problem" role="alert">{error}</p>}
      <div className="small-dialog-actions">
        <span className="hint import-safe">{tr("web.import.safe", { name: preview.name })}</span>
        <button type="button" className="button" autoFocus disabled={busy} onClick={close}>{tr("web.cancel")}</button>
        <button type="button" className="button primary" disabled={busy || !chosen.size} onClick={() => { void start(); }}>
          {busy ? tr("web.import.running") : tr("web.import.take", { count: chosen.size })}
        </button>
      </div>
    </section>
  </div>;
}

function ImportKind({ kind, items, chosen, tick }: {
  kind: string; items: ImportItem[]; chosen: ReadonlySet<string>; tick: (items: ImportItem[], on: boolean) => void;
}) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const all = useRef<HTMLInputElement>(null);
  const ticked = items.filter((item) => chosen.has(item.id)).length;
  const some = ticked > 0 && ticked < items.length;
  useEffect(() => { if (all.current) all.current.indeterminate = some; }, [some]);
  const name = tr(`web.import.kind.${kind}`);
  return <div className="import-kind">
    <div className="import-kind-head">
      <input ref={all} type="checkbox" aria-label={name} checked={ticked === items.length}
        onChange={(event) => tick(items, event.target.checked)} />
      <button type="button" className="import-kind-name" aria-expanded={open} onClick={() => setOpen(!open)}>
        <b>{name}</b><span className="hint">{ticked === items.length ? items.length : `${ticked} / ${items.length}`}</span>
        <Icon name="chevron" size={13} />
      </button>
    </div>
    {open && <ul>{items.map((item) => <li key={item.id}><label>
      <input type="checkbox" checked={chosen.has(item.id)} onChange={(event) => tick([item], event.target.checked)} />
      <span className="import-title">{item.title}</span>
      <ItemDetail item={item} />
    </label></li>)}</ul>}
  </div>;
}

function ItemDetail({ item }: { item: ImportItem }) {
  const tr = useT();
  if (item.kind === "permissions") return <span className="hint">{tr(`web.import.effect.${item.detail}`)}</span>;
  if (item.kind !== "sessions") return <span className="hint" title={item.detail}>{item.detail}</span>;
  const style = { month: "short", day: "numeric" } as const;
  const day = item.updated_at && new Date(item.updated_at * 1000).toLocaleDateString(getLocale(), style);
  return <span className="hint" title={item.project}>{[item.project.split("/").at(-1), day].filter(Boolean).join(" · ")}</span>;
}
