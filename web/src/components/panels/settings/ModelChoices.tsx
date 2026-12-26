import { useCallback, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../../i18n";
import type { ModelOverview, RuntimeSetting } from "../../../types";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { MenuItem } from "../../ui/Menu";
import { placeMenu } from "../../ui/menuPosition";
import type { SectionContext } from "./entries";
import { SettingRow } from "./fields";
import { groupModelRows, modelHint, modelRows, rowMark, type ModelRow } from "../../models/modelGroups";

type Choice = { ref: string; name: string; available: boolean; meta?: string; row: ModelRow };
type ChoiceGroup = { id: string; name: string; models: Choice[] };

function choiceGroups(
  overview: ModelOverview | undefined, initial: string[], other: string, tr: (key: string) => string,
): ChoiceGroup[] {
  // Saved refs come first so a saved spelling wins over the catalog's for the same model.
  const ready = new Set(overview?.providers.filter(({ status }) => status === "ready").map(({ id }) => id));
  const offered = (overview?.models ?? []).filter((model) => ready.has(model.provider) && model.enabled !== false);
  const saved = new Set(initial);
  const rows = modelRows(overview, [...initial, ...offered.map(({ ref }) => ref)]);
  const available = (row: ModelRow) => row.catalogRef !== undefined && row.reachable && !row.disabled;
  return groupModelRows(overview, rows.filter((row) => available(row) || saved.has(row.ref)), other)
    .map(({ id, name, rows: members }) => ({
      id, name,
      models: members.map((row) => ({
        ref: row.ref, name: row.name, available: available(row), meta: modelHint(row, tr) || undefined, row,
      })),
    }));
}

export function ModelChoices({ item, ctx }: { item: RuntimeSetting; ctx: SectionContext }) {
  const tr = useT();
  const overview = ctx.runtime.view?.models;
  const configured = Array.isArray(item.value) ? item.value.map(String) : [];
  const automatic = overview?.automatic_choices ?? [];
  const custom = configured.length > 0;
  const active = custom ? configured : automatic;
  const [initial, setInitial] = useState<string[] | null>(null);
  const [pending, setPending] = useState(false);
  const edit = useRef<HTMLButtonElement>(null);
  const editorId = useId();
  const editing = initial !== null;
  const close = useCallback((restoreFocus = true) => {
    setInitial(null);
    if (restoreFocus) requestAnimationFrame(() => edit.current?.focus({ preventScroll: true }));
  }, []);
  const save = async (models: string[] | null) => {
    if (pending) return false;
    setPending(true);
    try {
      const saved = await ctx.runtime.save(item.key, models, "user");
      if (saved) close();
      return saved;
    } finally {
      setPending(false);
    }
  };
  const summaryKey = custom ? "web.models.custom_choices" : "web.models.automatic_choices";
  const summary = tr(active.length === 1 ? `${summaryKey}_one` : summaryKey, { count: active.length });
  return <>
    <SettingRow item={item} ctx={ctx.field} showMenu={false} control={({ disabled, label }) =>
      <div className="model-role-picker">
        <button ref={edit} type="button" className="mpick" disabled={disabled || pending} aria-label={label}
          aria-haspopup="dialog" aria-expanded={editing} aria-controls={editing ? editorId : undefined}
          onClick={() => { if (editing) close(); else setInitial([...new Set(active)]); }}>
          <span className="mp-main"><span className="mp-name">{summary}</span></span>
          <Icon name="chevDown" size={14} className="mp-caret" />
        </button>
      </div>} />
    {initial && !item.env_override && <ModelChoiceEditor
      id={editorId} anchor={edit} initial={initial} overview={overview}
      automatic={automatic} custom={custom} pending={pending} onClose={close} onSave={save} />}
  </>;
}

function ModelChoiceEditor({ id, anchor, initial, overview, automatic, custom, pending, onClose, onSave }: {
  id: string; anchor: { current: HTMLButtonElement | null }; initial: string[]; overview?: ModelOverview;
  automatic: string[]; custom: boolean; pending: boolean;
  onClose: (restoreFocus?: boolean) => void; onSave: (refs: string[] | null) => Promise<boolean>;
}) {
  const tr = useT();
  const [draft, setDraft] = useState<string[] | null>(() => custom ? initial : null);
  const [query, setQuery] = useState("");
  const [failed, setFailed] = useState(false);
  const panel = useRef<HTMLFormElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const availableList = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = panel.current;
    const trigger = anchor.current;
    if (!node || !trigger) return;
    const scroller = trigger.closest(".set-body");
    const reposition = () => {
      const rect = trigger.getBoundingClientRect();
      const bounds = scroller?.getBoundingClientRect();
      if (rect.bottom < (bounds?.top ?? 0) || rect.top > (bounds?.bottom ?? window.innerHeight)) {
        onClose(false);
        return;
      }
      const room = Math.max(rect.top, window.innerHeight - rect.bottom);
      node.style.width = `${rect.width}px`;
      const height = Math.max(0, Math.min(460, room - 14));
      node.style.maxHeight = `${height}px`;
      node.toggleAttribute("data-short", height < 280);
      const { left, top } = placeMenu(rect, node.getBoundingClientRect(), "end", "auto");
      node.style.left = `${left}px`;
      node.style.top = `${top}px`;
    };
    reposition();
    const frame = requestAnimationFrame(() => node.classList.add("show"));
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(reposition);
    observer?.observe(node);
    observer?.observe(trigger);
    window.addEventListener("resize", reposition);
    window.addEventListener("scroll", reposition, true);
    node.focus({ preventScroll: true });
    return () => {
      cancelAnimationFrame(frame);
      observer?.disconnect();
      window.removeEventListener("resize", reposition);
      window.removeEventListener("scroll", reposition, true);
    };
  }, [anchor, onClose]);
  useLayoutEffect(() => {
    const dismiss = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!pending && !panel.current?.contains(target) && !anchor.current?.contains(target)) onClose(false);
    };
    window.addEventListener("pointerdown", dismiss, true);
    return () => window.removeEventListener("pointerdown", dismiss, true);
  }, [anchor, onClose, pending]);

  const selected = draft ?? automatic;
  const other = tr("web.models.other_choices");
  const groups = useMemo(() => choiceGroups(overview, selected, other, tr), [overview, selected, other, tr]);
  const options = new Map(groups.flatMap(({ models }) => models.map((model) => [model.ref, model] as const)));
  const checked = new Set(selected);
  const needle = query.trim().toLowerCase();
  const results = groups.map((group) => ({
    ...group,
    models: group.models.filter(({ name, ref, available }) => available && !checked.has(ref) &&
      [name, ref, group.name].some((text) => text.toLowerCase().includes(needle))),
  })).filter(({ models }) => models.length > 0);
  const changed = draft === null
    ? custom
    : !custom || draft.length !== initial.length || draft.some((ref, index) => ref !== initial[index]);
  const canSave = changed && (draft === null || draft.length > 0);
  const remove = (ref: string) => {
    setDraft(selected.filter((item) => item !== ref));
    search.current?.focus({ preventScroll: true });
  };
  const add = (ref: string) => {
    availableList.current?.focus({ preventScroll: true });
    setDraft([...selected, ref]);
  };

  return createPortal(<form ref={panel} id={id} className="menu menu-popover model-choices-popover"
    data-match-width="exact" role="dialog" tabIndex={-1} aria-label={tr("web.setting.llm.models")} aria-busy={pending}
    onKeyDown={(event) => {
      if (isImeComposing(event)) return;
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        if (!pending) onClose();
      }
      if (event.key !== "Tab" || pending) return;
      const controls = panel.current?.querySelectorAll("button:not(:disabled), input:not(:disabled)");
      const first = controls?.[0];
      const last = controls?.[controls.length - 1];
      if (event.target === (event.shiftKey ? first : last) || (event.shiftKey && event.target === panel.current)) {
        event.preventDefault();
        onClose();
      }
    }}
    onSubmit={(event) => {
      event.preventDefault();
      if (pending || !canSave) return;
      setFailed(false);
      void onSave(draft).then((saved) => { if (!saved) setFailed(true); });
    }}>
    <section className="model-choices-selected" aria-label={tr("web.models.selected_models")}>
      <div className="menu-h">{tr(draft === null ? "web.models.automatic_draft" : "web.models.choices_selected",
        { count: selected.length })}</div>
      <div className="model-choices-selected-list">
        {selected.map((ref) => {
          const model = options.get(ref);
          const hint = model?.available ? model.meta : tr("web.models.choice_unavailable");
          const label = model?.name ?? ref;
          const icon = rowMark(model?.row ?? modelRows(overview, [ref])[0]);
          return <MenuItem key={ref} item={{ label, hint, icon }} end={
            <button type="button" className="icon-button model-choice-remove" disabled={pending}
              aria-label={tr("web.models.remove", { name: label })} onClick={() => remove(ref)}>
              <Icon name="x" size={14} />
            </button>
          } />;
        })}
        {selected.length === 0 && <p className="menu-h">{tr("web.models.choose_at_least_one")}</p>}
      </div>
    </section>
    <section className="model-choices-available" aria-label={tr("web.models.available_to_add")}>
      <div className="menu-h">{tr("web.models.available_to_add")}</div>
      <label className="menu-search">
        <Icon name="search" size={14} />
        <input ref={search} type="search" value={query} disabled={pending} aria-label={tr("web.settings.model_search")}
          placeholder={tr("web.models.search_to_add")}
          onKeyDown={(event) => { if (!isImeComposing(event) && event.key === "Enter") event.preventDefault(); }}
          onChange={(event) => setQuery(event.target.value)} />
      </label>
      <div className="model-choices-items" ref={availableList} tabIndex={-1}>
        {results.map(({ id, name, models }) => <div key={id} role="group" aria-label={name}>
          <div className="menu-h">{name}</div>
          {models.map((model) => <MenuItem key={model.ref} item={{
            label: model.name, hint: model.meta, icon: rowMark(model.row), disabled: pending,
          }} end={<span className="menu-check"><Icon name="plus" size={14} /></span>} onClick={() => add(model.ref)} />)}
        </div>)}
        {results.length === 0 && <p className="menu-h">
          {tr(needle ? "web.providers.no_matching_models" : "web.models.no_models_to_add")}
        </p>}
      </div>
    </section>
    {failed && <div className="settings-problem" role="alert">{tr("web.models.choices_save_failed")}</div>}
    <div className="small-dialog-actions model-choices-actions">
      {draft !== null && <button type="button" className="button model-choices-restore" disabled={pending} onClick={() => {
        setDraft(null);
        setQuery("");
        search.current?.focus({ preventScroll: true });
      }}>{tr("web.models.restore_automatic")}</button>}
      <button type="button" className="button" disabled={pending} onClick={() => onClose()}>{tr("web.cancel")}</button>
      <button type="submit" className="button primary" disabled={pending || !canSave}>{tr("web.models.save_choices")}</button>
    </div>
  </form>, document.body);
}
