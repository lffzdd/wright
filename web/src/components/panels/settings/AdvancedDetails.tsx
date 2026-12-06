import { useState } from "react";
import { api } from "../../../api";
import { copyText } from "../../../app/browser";
import { useT } from "../../../i18n";
import type { ConfigFileView } from "../../../types";
import { CodeView } from "../../code/CodeView";
import { languageForPath } from "../../code/highlight";
import { Icon } from "../../ui/Icon";

export type SettingsFile = { key: string; scope: "user" | "project"; label: string; path: string };

/** `~/…` for the home folder and `./…` inside the project; anything else stays whole. */
export function shortPath(path: string, home?: string, projectRoot?: string | null) {
  const under = (root: string | null | undefined) => Boolean(root) && path.startsWith(`${root}/`);
  if (under(projectRoot)) return `./${path.slice(String(projectRoot).length + 1)}`;
  if (under(home)) return `~${path.slice(String(home).length)}`;
  return path;
}

const message = (error: unknown) => error instanceof Error ? error.message : String(error);

/** The file's contents, read-only, under its row. */
function FilePreview({ view, error }: { view: ConfigFileView | null; error: string }) {
  const tr = useT();
  if (error) return <p className="form-error settings-file-preview-note">{error}</p>;
  if (!view) return <p className="hint settings-file-preview-note">{tr("web.panel.loading")}</p>;
  if (!view.exists) return <p className="hint settings-file-preview-note">{tr("web.settings.file_missing")}</p>;
  return <div className="settings-file-preview">
    {view.masked && <p className="hint">{tr("web.settings.file_masked")}</p>}
    <CodeView variant="panel" lang={languageForPath(view.path)} label={view.path}
      lines={view.text.replace(/\n$/, "").split("\n").map((text, index) => ({ num: index + 1, text }))} />
    {view.truncated && <p className="hint">{tr("web.settings.file_truncated")}</p>}
  </div>;
}

/**
 * One configuration file as a settings row: its name and path, then view (read-only, here), open
 * (in the desktop's editor) and copy path.
 */
export function SettingsFileRow({ file, projectId, home, projectRoot }: {
  file: SettingsFile; projectId: string | null; home?: string; projectRoot?: string | null;
}) {
  const tr = useT();
  const [copied, setCopied] = useState(false);
  const [viewing, setViewing] = useState(false);
  const [view, setView] = useState<ConfigFileView | null>(null);
  const [error, setError] = useState("");
  const shown = shortPath(file.path, home, projectRoot);
  const copy = () => {
    void copyText(file.path).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    }).catch(() => undefined);
  };
  const toggleView = () => {
    if (viewing) { setViewing(false); return; }
    setViewing(true); setView(null); setError("");
    api.configFile(projectId, file.key).then(setView).catch((failure) => setError(message(failure)));
  };
  const open = () => {
    setError("");
    api.openConfigFile(projectId, file.key).catch((failure) => { setViewing(true); setError(message(failure)); });
  };
  const named = (key: string) => tr(key, { name: file.label });
  return <div className="settings-file-entry settings-gated">
    <div className="settings-row srow">
      <div className="row-txt">
        <span className="settings-label row-t">{file.label}</span>
        <p className="hint"><code className="path-chip" title={file.path}>{shown}</code></p>
      </div>
      <div className="row-ctl settings-file-actions">
        <button type="button" className={`icon-button${viewing ? " on" : ""}`} aria-expanded={viewing}
          aria-label={named("web.settings.file_view")} title={named("web.settings.file_view")} onClick={toggleView}>
          <Icon name="eye" size={15} /></button>
        <button type="button" className="icon-button" aria-label={named("web.settings.file_open")}
          title={named("web.settings.file_open")} onClick={open}><Icon name="external" size={15} /></button>
        <button type="button" className="icon-button" aria-label={named("web.settings.copy_file_path")}
          title={tr(copied ? "web.copied" : "web.settings.copy_path")} onClick={copy}>
          <Icon name={copied ? "check" : "copy"} size={15} /></button>
      </div>
    </div>
    {viewing && <FilePreview view={view} error={error} />}
  </div>;
}

/** One process environment variable as a settings row: name and what it does, then its value or "Not set". */
export function SettingsEnvRow({ item }: { item: { name: string; value: string | null; description: string } }) {
  const tr = useT();
  const key = `web.settings.env.${item.name}`;
  const description = tr(key) === key ? item.description : tr(key);
  return <div className="settings-row srow settings-gated settings-env-row">
    <div className="row-txt">
      <span className="settings-label row-t"><code>{item.name}</code></span>
      {description && <p className="hint">{description}</p>}
    </div>
    <div className="row-ctl">
      {item.value
        ? <code className="path-chip" title={item.value}>{item.value}</code>
        : <span className="settings-env-unset">{tr("web.runtime.empty")}</span>}
    </div>
  </div>;
}
