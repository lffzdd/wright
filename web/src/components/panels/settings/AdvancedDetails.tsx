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

function splitPath(path: string) {
  const cut = path.lastIndexOf("/") + 1;
  return { folder: path.slice(0, cut), name: path.slice(cut) };
}

function FileRow({ file, shown, copied, onCopy }: {
  file: SettingsFile; shown: string; copied: boolean; onCopy: () => void;
}) {
  const tr = useT();
  const { folder, name } = splitPath(shown);
  return <div className="settings-file">
    <dt>{file.label}</dt>
    <dd className="settings-file-val">
      {/* The folder gives way first, so the file name always shows. */}
      <code title={file.path}><span className="settings-file-dir">{folder}</span><span>{name}</span></code>
      <button type="button" className="icon-button sm settings-file-copy"
        aria-label={tr("web.settings.copy_file_path", { name: `${file.label} (${shown})` })}
        title={tr(copied ? "web.copied" : "web.settings.copy_path")} onClick={onCopy}>
        <Icon name={copied ? "check" : "copy"} size={12} />
      </button>
    </dd>
  </div>;
}

/** Configuration files, for all projects and for this one, each with a copy button. */
export function SettingsFileList({ files, home, projectRoot }: {
  files: SettingsFile[]; home?: string; projectRoot?: string | null;
}) {
  const tr = useT();
  const [copiedPath, setCopiedPath] = useState("");
  const copy = (path: string) => {
    void copyText(path).then(() => {
      setCopiedPath(path);
      window.setTimeout(() => setCopiedPath((current) => current === path ? "" : current), 1600);
    }).catch(() => undefined);
  };
  const groups = (["user", "project"] as const)
    .map((scope) => ({ scope, rows: files.filter((file) => file.scope === scope) }))
    .filter((group) => group.rows.length > 0);
  return <div className="settings-files-groups settings-gated">
    {groups.map(({ scope, rows }) => <section key={scope} className="settings-files-group">
      <h4>{tr(scope === "user" ? "web.settings.files.all_projects" : "web.settings.files.this_project")}</h4>
      <dl className="settings-files">
        {rows.map((file) => <FileRow key={`${scope}-${file.label}`} file={file}
          shown={shortPath(file.path, home, projectRoot)} copied={copiedPath === file.path}
          onCopy={() => copy(file.path)} />)}
      </dl>
    </section>)}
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
