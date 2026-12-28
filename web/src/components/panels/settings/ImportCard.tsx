import { useEffect, useState } from "react";
import { useT } from "../../../i18n";
import { Icon } from "../../ui/Icon";
import { PanelNotice, noteOf, type Notice } from "../shared";
import { ImportDialog } from "./ImportDialog";
import { importTools, takeImport, previewImport, type ImportPreview, type ImportTool } from "./importing";

/** One row for each other coding agent on this computer. */
export function ImportCard({ projectId, onImported }: { projectId: string | null; onImported: () => void }) {
  const tr = useT();
  const [tools, setTools] = useState<ImportTool[] | null>(null);
  const [shown, setShown] = useState<ImportPreview | null>(null);
  const [notice, setNotice] = useState<Notice>({ tone: "idle", text: "" });
  useEffect(() => {
    let mounted = true;
    importTools(projectId).then((view) => { if (mounted) setTools(view.tools ?? null); }).catch(() => undefined);
    return () => { mounted = false; };
  }, [projectId]);

  const look = async (tool: ImportTool) => {
    setNotice({ tone: "busy", text: tr("web.panel.loading") });
    try {
      setShown(await previewImport(projectId, tool.key));
      setNotice({ tone: "idle", text: "" });
    } catch (error) {
      setNotice(noteOf(error));
    }
  };
  const take = async (chosen: string[]) => {
    if (!shown) return;
    const result = await takeImport(projectId, shown.tool, chosen);
    setShown(null);
    const failed = result.failed.map((item) => `${item.title}: ${item.error}`).join("\n");
    const done = tr("web.import.done", { count: result.imported.length, name: shown.name });
    setNotice({ tone: failed ? "error" : "ok", text: failed ? `${done}\n${tr("web.import.failed")}\n${failed}` : done });
    onImported();
  };

  if (!tools) return null;
  if (!tools.length) return <p className="hint settings-gated">{tr("web.import.none")}</p>;
  return <>
    {tools.map((tool) => <div key={tool.key} className="settings-row srow">
      <div className="runtime-meta row-txt"><span className="settings-label row-t">{tr("web.import.from", { name: tool.name })}</span></div>
      <button type="button" className="button sbtn" disabled={notice.tone === "busy"} onClick={() => { void look(tool); }}>
        <Icon name="download" size={14} />{tr("web.import.look")}
      </button>
    </div>)}
    <PanelNotice notice={notice} />
    {shown && <ImportDialog preview={shown} take={take} close={() => setShown(null)} />}
  </>;
}
