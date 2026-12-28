import { type FormEvent, useState } from "react";
import { useT } from "../../i18n";
import { FolderDialog } from "./FolderDialog";

/** Fetch a repository into the folder that is shown. */
function CloneRow({ clone }: { clone: (url: string) => Promise<void> }) {
  const tr = useT();
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    clone(url.trim()).catch((reason) => {
      setError(reason instanceof Error ? reason.message : String(reason));
      setBusy(false);
    });
  };
  return <form className="folder-clone" onSubmit={submit}>
    <label htmlFor="clone-address">{tr("web.folder.clone")}</label>
    <div className="folder-bar">
      <input id="clone-address" value={url} spellCheck={false} disabled={busy} placeholder="https://github.com/owner/repo"
        onChange={(event) => setUrl(event.target.value)} />
      <button type="submit" className="button" disabled={busy || !url.trim()}>
        {tr(busy ? "web.folder.cloning" : "web.folder.clone_action")}
      </button>
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
  </form>;
}

/** Pick a local folder and register it as a workspace. */
export function AddWorkspaceDialog({ close, register }: {
  close: () => void;
  register: (path: string, cloneFrom?: string) => Promise<void>;
}) {
  const tr = useT();
  return <FolderDialog title={tr("web.register_workspace")} help={tr("web.folder.help")} action={tr("web.folder.add")}
    close={close} choose={(path) => register(path)}
    extra={(parent) => <CloneRow clone={(url) => register(parent, url).then(close)} />} />;
}
