import { useT } from "../../i18n";
import { FolderDialog } from "./FolderDialog";

/** Pick a local folder and register it as a workspace. */
export function AddWorkspaceDialog({ close, register }: {
  close: () => void;
  register: (path: string) => Promise<void>;
}) {
  const tr = useT();
  return <FolderDialog title={tr("web.register_workspace")} help={tr("web.folder.help")} action={tr("web.folder.add")}
    close={close} choose={register} />;
}
