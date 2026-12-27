import { useRef, useState } from "react";
import { api } from "../../../api";
import { downloadText } from "../../../app/browser";
import { useT } from "../../../i18n";
import { Icon } from "../../ui/Icon";
import { confirmDialog } from "../../ui/dialogs";
import { isImeComposing } from "../../ui/keyboard";
import { PanelNotice, noteOf, type Notice } from "../shared";

const CATEGORIES = ["preferences", "settings", "permissions", "providers", "mcp", "hooks"] as const;
type Category = (typeof CATEGORIES)[number];
type PanelMode = null | "export" | "import" | "reset";

function detectCategories(document: unknown): Category[] {
  if (!document || typeof document !== "object") return [];
  const bag = (document as { categories?: unknown }).categories;
  if (!bag || typeof bag !== "object") return [];
  const keys = new Set(Object.keys(bag as Record<string, unknown>));
  return CATEGORIES.filter((category) => keys.has(category));
}

function CategoryPicker({
  options,
  selected,
  onToggle,
  onAll,
  onNone,
}: {
  options: readonly Category[];
  selected: readonly Category[];
  onToggle: (category: Category) => void;
  onAll: () => void;
  onNone: () => void;
}) {
  const tr = useT();
  const allSelected = options.length > 0 && options.every((item) => selected.includes(item));
  return <div className="bundle-picker">
    <div className="bundle-picker-head">
      <span>{tr("web.settings.bundle_pick_hint")}</span>
      {options.length > 1 && <button type="button" className="text-button"
        onClick={allSelected ? onNone : onAll}>
        {tr(allSelected ? "web.settings.bundle_select_none" : "web.settings.bundle_select_all")}
      </button>}
    </div>
    <div className="bundle-chips">
      {options.map((category) => {
        const active = selected.includes(category);
        return <label key={category} className={`bundle-chip${active ? " on" : ""}`}>
          <input type="checkbox" checked={active} onChange={() => onToggle(category)} />
          <span className="bundle-box" aria-hidden="true">{active && <Icon name="check" size={11} strokeWidth={2.5} />}</span>
          <span>{tr(`web.settings.bundle.${category}`)}</span>
        </label>;
      })}
    </div>
  </div>;
}

export function ConfigurationBundle({ projectId, onApplied }: { projectId: string | null; onApplied: () => void }) {
  const tr = useT();
  const [mode, setMode] = useState<PanelMode>(null);
  const [selected, setSelected] = useState<Category[]>([...CATEGORIES]);
  const [importDraft, setImportDraft] = useState<{
    filename: string; document: unknown; available: Category[];
  } | null>(null);
  const [notice, setNotice] = useState<Notice>({ tone: "idle", text: "" });
  const input = useRef<HTMLInputElement>(null);
  const busy = notice.tone === "busy";

  const toggle = (category: Category) => {
    setSelected((current) => current.includes(category)
      ? current.filter((item) => item !== category)
      : [...current, category]);
  };
  const closeDrawer = () => {
    setMode(null);
    setImportDraft(null);
  };
  const openExport = () => {
    setNotice({ tone: "idle", text: "" });
    if (mode === "export") { closeDrawer(); return; }
    setImportDraft(null);
    setSelected([...CATEGORIES]);
    setMode("export");
  };
  const openReset = () => {
    setNotice({ tone: "idle", text: "" });
    if (mode === "reset") { closeDrawer(); return; }
    setImportDraft(null);
    setSelected([]);
    setMode("reset");
  };

  const run = async (work: () => Promise<string>) => {
    setNotice({ tone: "busy", text: tr("web.panel.loading") });
    try {
      const text = await work();
      setNotice(text ? { tone: "ok", text } : { tone: "idle", text: "" });
    } catch (error) {
      setNotice(noteOf(error));
    }
  };

  const exportBackup = () => run(async () => {
    const bundle = await api.exportConfiguration(projectId, selected);
    downloadText("wright-settings.json", JSON.stringify(bundle, null, 2));
    closeDrawer();
    return tr("web.settings.bundle_exported");
  });

  const handleFile = async (file: File) => {
    setNotice({ tone: "idle", text: "" });
    if (file.size > 2_000_000) {
      setNotice({ tone: "error", text: tr("web.settings.bundle_too_large") });
      return;
    }
    try {
      const document: unknown = JSON.parse(await file.text());
      const available = detectCategories(document);
      if (!available.length) {
        setNotice({ tone: "error", text: tr("web.settings.bundle_invalid_file") });
        return;
      }
      setImportDraft({ filename: file.name, document, available });
      setSelected(available);
      setMode("import");
    } catch {
      setNotice({ tone: "error", text: tr("web.settings.bundle_invalid_file") });
    }
  };

  const apply = (operation: "import" | "reset") => run(async () => {
    const document = operation === "import" ? importDraft?.document : undefined;
    const body = { operation, categories: selected, document };
    const proposed = await api.applyConfiguration(projectId, body);
    if (!proposed.files.length) {
      closeDrawer();
      return tr("web.settings.bundle_no_changes");
    }
    const changes = selected.map((category) => tr(`web.settings.bundle.${category}`)).join(", ");
    const preview = proposed.changes.map(({ path, keys }) => `${path}\n  ${keys.join(", ")}`).join("\n");
    const confirmed = await confirmDialog({
      title: tr(`web.settings.bundle_${operation}_confirm`),
      message: `${changes}\n\n${preview}`,
      danger: true,
    });
    if (!confirmed) return "";
    const result = await api.applyConfiguration(projectId, { ...body, revision: proposed.revision });
    if (!result.applied) throw new Error(tr("web.settings.bundle_not_applied"));
    onApplied();
    closeDrawer();
    return tr("web.saved");
  });

  return <fieldset className="configuration-bundle" disabled={busy} onKeyDown={(event) => {
    if (isImeComposing(event) || event.key !== "Escape" || !mode) return;
    event.preventDefault();
    event.stopPropagation();
    closeDrawer();
  }}>
    <legend className="sr-only">{tr("web.settings.bundle")}</legend>
    <input ref={input} type="file" accept="application/json,.json" hidden onChange={(event) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (file) void handleFile(file);
    }} />

    <div className="srow">
      <div className="row-txt">
        <div className="row-t">{tr("web.settings.bundle_export_title")}</div>
        <p className="hint">{tr("web.settings.bundle_export_hint")}</p>
      </div>
      <button type="button" className="button sbtn" aria-expanded={mode === "export"} onClick={openExport}>
        <Icon name="download" size={14} />{tr("web.settings.bundle_export")}
      </button>
    </div>
    {mode === "export" && <div className="bundle-drawer">
      <CategoryPicker options={CATEGORIES} selected={selected} onToggle={toggle}
        onAll={() => setSelected([...CATEGORIES])} onNone={() => setSelected([])} />
      <div className="bundle-drawer-actions">
        <button type="button" className="text-button" onClick={closeDrawer}>{tr("web.cancel")}</button>
        <button type="button" className="button sbtn primary" disabled={!selected.length}
          onClick={() => void exportBackup()}>
          <Icon name="download" size={13} />{tr("web.settings.bundle_download")}
        </button>
      </div>
    </div>}

    <div className="srow">
      <div className="row-txt">
        <div className="row-t">{tr("web.settings.bundle_import_title")}</div>
        <p className="hint">{tr("web.settings.bundle_import_hint")}</p>
      </div>
      <button type="button" className="button sbtn" onClick={() => input.current?.click()}>
        <Icon name="share" size={14} />{tr("web.settings.bundle_import")}
      </button>
    </div>
    {mode === "import" && importDraft && <div className="bundle-drawer">
      <div className="bundle-file-tag">
        <span className="mono">{importDraft.filename}</span>
      </div>
      <CategoryPicker options={importDraft.available} selected={selected} onToggle={toggle}
        onAll={() => setSelected([...importDraft.available])} onNone={() => setSelected([])} />
      <div className="bundle-drawer-actions">
        <button type="button" className="text-button" onClick={closeDrawer}>{tr("web.cancel")}</button>
        <button type="button" className="button sbtn primary" disabled={!selected.length}
          onClick={() => void apply("import")}>
          {tr("web.settings.bundle_preview_import")}
        </button>
      </div>
    </div>}

    <PanelNotice notice={notice} />

    <div className="set-sec">
      <h3 className="set-sec-h">{tr("web.settings.bundle_danger")}</h3>
      <div className="danger-box">
        <div className="srow">
          <div className="row-txt">
            <div className="row-t">{tr("web.settings.bundle_reset_title")}</div>
            <p className="hint">{tr("web.settings.bundle_reset_hint")}</p>
          </div>
          <button type="button" className="button sbtn danger" aria-expanded={mode === "reset"} onClick={openReset}>
            {tr("web.settings.bundle_reset")}
          </button>
        </div>
        {mode === "reset" && <div className="bundle-drawer danger">
          <CategoryPicker options={CATEGORIES} selected={selected} onToggle={toggle}
            onAll={() => setSelected([...CATEGORIES])} onNone={() => setSelected([])} />
          <div className="bundle-drawer-actions">
            <button type="button" className="text-button" onClick={closeDrawer}>{tr("web.cancel")}</button>
            <button type="button" className="button sbtn danger" disabled={!selected.length}
              onClick={() => void apply("reset")}>
              {tr("web.settings.bundle_preview_reset")}
            </button>
          </div>
        </div>}
      </div>
    </div>
  </fieldset>;
}
