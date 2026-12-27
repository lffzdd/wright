import { ArrowSquareOut } from "@phosphor-icons/react";
import { useContext } from "react";
import { useT } from "../../i18n";
import { OpenEditorContext } from "./openFile";

/** Only for files of the project: others have an absolute path. */
export function OpenInEditor({ path, line }: { path: string; line?: number }) {
  const tr = useT();
  const open = useContext(OpenEditorContext);
  if (!open || /^([/~]|[A-Za-z]:)/.test(path)) return null;
  return <button type="button" className="icon-button sm" onClick={() => open(path, line)}
    aria-label={`${tr("web.open_editor")} ${path}`} data-tip={tr("web.open_editor")} data-tip-pos="bottom">
    <ArrowSquareOut size={14} aria-hidden="true" /></button>;
}
