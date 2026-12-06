import { useState } from "react";
import { copyText } from "../../../app/browser";
import { useT } from "../../../i18n";
import { Icon } from "../../ui/Icon";

export type SettingsFile = { scope: "user" | "project"; label: string; path: string };

/** `~/…` for the home folder and `./…` inside the project; anything else stays whole. */
export function shortPath(path: string, home?: string, projectRoot?: string | null) {
  const under = (root: string | null | undefined) => Boolean(root) && path.startsWith(`${root}/`);
  if (under(projectRoot)) return `./${path.slice(String(projectRoot).length + 1)}`;
  if (under(home)) return `~${path.slice(String(home).length)}`;
  return path;
}

/** One configuration file as a settings row: its name, its path, and a copy button. */
export function SettingsFileRow({ file, home, projectRoot }: {
  file: SettingsFile; home?: string; projectRoot?: string | null;
}) {
  const tr = useT();
  const [copied, setCopied] = useState(false);
  const shown = shortPath(file.path, home, projectRoot);
  const copy = () => {
    void copyText(file.path).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    }).catch(() => undefined);
  };
  return <div className="settings-row srow settings-gated">
    <div className="row-txt">
      <span className="settings-label row-t">{file.label}</span>
      <p className="hint"><code className="path-chip" title={file.path}>{shown}</code></p>
    </div>
    <div className="row-ctl">
      <button type="button" className="button sbtn" onClick={copy}
        aria-label={tr("web.settings.copy_file_path", { name: `${file.label} (${shown})` })}>
        <Icon name={copied ? "check" : "copy"} size={13} />{tr(copied ? "web.copied" : "web.settings.copy_path")}
      </button>
    </div>
  </div>;
}

/** Process environment overrides: collapsed when none are active, auto-opened otherwise. */
export function SettingsEnvFold({
  items,
  searching,
}: {
  items: Array<{ name: string; value: string | null; description: string }>;
  searching: boolean;
}) {
  const tr = useT();
  const activeCount = items.filter((item) => Boolean(item.value)).length;
  const envText = (name: string, fallback: string) => {
    const key = `web.settings.env.${name}`;
    return tr(key) === key ? fallback : tr(key);
  };
  return <details className="settings-env-fold" open={activeCount > 0 || searching}>
    <summary className="settings-env-summary">
      <span>{tr("web.settings.group.environment")}</span>
      <span className="settings-env-count">
        {activeCount > 0
          ? tr("web.settings.env_active_count", { count: activeCount })
          : tr("web.settings.env_none_active")}
      </span>
    </summary>
    <dl className="settings-files settings-gated">
      {items.map((item) => <div key={item.name} className="settings-file">
        <dt><code>{item.name}</code></dt>
        <dd>
          {item.value ? <code>{item.value}</code> : <span className="hint">{tr("web.runtime.empty")}</span>}
          <p className="hint">{envText(item.name, item.description)}</p>
        </dd>
      </div>)}
    </dl>
  </details>;
}
