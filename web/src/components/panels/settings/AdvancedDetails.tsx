import { useState } from "react";
import { copyText } from "../../../app/browser";
import { useT } from "../../../i18n";
import { Icon } from "../../ui/Icon";

/** Read-only configuration file paths with one-click copy per row. */
export function SettingsFileList({ files }: { files: Array<[string, string]> }) {
  const tr = useT();
  const [copiedPath, setCopiedPath] = useState("");
  const copy = (path: string) => {
    void copyText(path).then(() => {
      setCopiedPath(path);
      window.setTimeout(() => setCopiedPath((current) => current === path ? "" : current), 1600);
    }).catch(() => undefined);
  };
  return <dl className="settings-files settings-gated">
    {files.map(([label, path]) => {
      const copied = copiedPath === path;
      return <div key={label} className="settings-file">
        <dt>{label}</dt>
        <dd className="settings-file-val">
          <code title={path}>{path}</code>
          <button type="button" className="icon-button icon-btn sm settings-file-copy"
            aria-label={tr("web.settings.copy_file_path", { name: label })}
            title={tr(copied ? "web.copied" : "web.settings.copy_path")}
            onClick={() => copy(path)}>
            <Icon name={copied ? "check" : "copy"} size={12} />
          </button>
        </dd>
      </div>;
    })}
  </dl>;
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
