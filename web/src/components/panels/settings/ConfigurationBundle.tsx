import { useRef, useState } from "react";
import { api } from "../../../api";
import { downloadText } from "../../../app/browser";
import { useT } from "../../../i18n";
import { Icon } from "../../ui/Icon";
import { confirmDialog } from "../../ui/dialogs";
import { PanelNotice, noteOf, type Notice } from "../shared";

const CATEGORIES = ["preferences", "settings", "permissions", "providers", "mcp", "hooks"];

export function ConfigurationBundle({ projectId, onApplied }: { projectId: string | null; onApplied: () => void }) {
  const tr = useT();
  const [selected, setSelected] = useState(["preferences", "settings"]);
  const [notice, setNotice] = useState<Notice>({ tone: "idle", text: "" });
  const input = useRef<HTMLInputElement>(null);
  const busy = notice.tone === "busy";
  const run = async (work: () => Promise<string>) => {
    setNotice({ tone: "busy", text: tr("web.panel.loading") });
    try {
      setNotice({ tone: "ok", text: await work() });
    } catch (error) {
      setNotice(noteOf(error));
    }
  };
  const exportBackup = () => run(async () => {
    const bundle = await api.exportConfiguration(projectId, selected);
    downloadText("wright-settings.json", JSON.stringify(bundle, null, 2));
    return tr("web.settings.bundle_exported");
  });
  const apply = (operation: "import" | "reset", file?: File) => run(async () => {
    if (file && file.size > 2_000_000) throw new Error(tr("web.settings.bundle_too_large"));
    const document: unknown = file ? JSON.parse(await file.text()) : undefined;
    const body = { operation, categories: selected, document };
    const proposed = await api.applyConfiguration(projectId, body);
    if (!proposed.files.length) return tr("web.settings.bundle_no_changes");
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
    return tr("web.saved");
  });
  const actions = [
    { key: "export", icon: "download", click: () => void exportBackup() },
    { key: "import", icon: "share", click: () => input.current?.click() },
  ] as const;
  return <fieldset className="configuration-bundle" disabled={busy}>
    <legend className="sr-only">{tr("web.settings.bundle")}</legend>
    <div className="srow bundle-categories">
      {CATEGORIES.map((category) => <label key={category}>
        <input type="checkbox" checked={selected.includes(category)} onChange={(event) => {
          const checked = event.target.checked;
          setSelected((current) => checked ? [...current, category] : current.filter((item) => item !== category));
        }} />
        {tr(`web.settings.bundle.${category}`)}
      </label>)}
    </div>
    <input ref={input} type="file" accept="application/json,.json" hidden onChange={(event) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (file) void apply("import", file);
    }} />
    {actions.map(({ key, icon, click }) => <div key={key} className="srow">
      <div className="row-txt">
        <div className="row-t">{tr(`web.settings.bundle_${key}_title`)}</div>
        <p className="hint">{tr(`web.settings.bundle_${key}_hint`)}</p>
      </div>
      <button type="button" className="button sbtn" disabled={!selected.length} onClick={click}>
        <Icon name={icon} size={14} />{tr(`web.settings.bundle_${key}`)}
      </button>
    </div>)}
    <div className="set-sec">
      <h3 className="set-sec-h">{tr("web.settings.bundle_danger")}</h3>
      <div className="danger-box">
        <div className="srow">
          <div className="row-txt"><div className="row-t">{tr("web.settings.bundle_reset_title")}</div>
            <p className="hint">{tr("web.settings.bundle_reset_hint")}</p></div>
          <button type="button" className="button sbtn danger" disabled={!selected.length} onClick={() => void apply("reset")}>
            {tr("web.settings.bundle_reset")}
          </button>
        </div>
      </div>
    </div>
    <PanelNotice notice={notice} />
  </fieldset>;
}
