import { useRef, useState } from "react";
import { droppedFiles } from "../../../app/droppedFiles";
import { useT } from "../../../i18n";
import type { KnowledgeStatusView, KnowledgeWhere } from "../../../types";
import { FolderDialog } from "../../session/FolderDialog";
import { confirmDialog, promptDialog } from "../../ui/dialogs";
import { Icon } from "../../ui/Icon";
import { MenuButton } from "../../ui/Menu";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { KnowledgeSourceRow } from "./KnowledgeSourceRow";
import type { Knowledge } from "./useKnowledge";

const ACCEPTED = ".pdf,.docx,.docm,.md,.markdown,.mdx,.rst,.txt,.html,.htm,.csv,.json,.yaml,.yml,text/*";

/** The files, folders and pages of this project, or of all projects, and adding more. */
export function KnowledgeSources({ knowledge, status }: { knowledge: Knowledge; status: KnowledgeStatusView }) {
  const tr = useT();
  const [chosen, setChosen] = useState<KnowledgeWhere>("project");
  const [dragging, setDragging] = useState(false);
  const [browsing, setBrowsing] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const where = status.project ? chosen : "everywhere";
  const { sources, job, truncated } = status[where] ?? status.everywhere;
  const adding = Boolean(knowledge.adding);

  const addPage = async () => {
    const url = await promptDialog({
      title: tr("web.knowledge.add_page_title"), message: tr("web.knowledge.add_page_hint"), placeholder: "https://",
      confirmLabel: tr("web.knowledge.add"),
    });
    if (url?.trim()) await knowledge.add(where, { url: url.trim() });
  };
  const remove = async (id: string, name: string, copy: boolean) => {
    const message = tr(copy ? "web.knowledge.remove_copy" : "web.knowledge.remove_path");
    if (await confirmDialog({ title: tr("web.knowledge.remove_confirm", { name }), message, danger: copy })) await knowledge.remove(where, id);
  };
  const rebuild = async () => {
    const message = tr(status.search === "hybrid" ? "web.knowledge.rebuild_vectors" : "web.knowledge.rebuild_hint");
    if (await confirmDialog({ title: tr("web.knowledge.rebuild"), message, confirmLabel: tr("web.knowledge.rebuild") })) await knowledge.rebuild();
  };
  const choices = [
    { label: tr("web.knowledge.choose_files"), icon: "file" as const, run: () => picker.current?.click() },
    { label: tr("web.knowledge.choose_folder"), icon: "folder" as const, run: () => setBrowsing(true) },
    { label: tr("web.knowledge.add_page"), icon: "globe" as const, run: () => { void addPage(); } },
  ];
  const progress = () => {
    if (adding) return tr("web.knowledge.adding", { name: knowledge.adding });
    if (job.running) return job.total ? tr("web.knowledge.indexing", { done: job.done, total: job.total }) : tr("web.knowledge.checking");
    if (job.error) return tr("web.knowledge.index_failed", { error: job.error });
    return tr(truncated ? "web.knowledge.truncated" : "web.knowledge.follows");
  };

  return <section className={`knowledge-sources${dragging ? " drag" : ""}`}
    onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
    onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragging(false); }}
    onDrop={(event) => {
      event.preventDefault();
      setDragging(false);
      if (!adding) void droppedFiles(event.dataTransfer).then((files) => knowledge.upload(where, files));
    }}>
    <div className="knowledge-head">
      <h3>{tr("web.knowledge.sources")}</h3>
      {status.project && <SegmentedControl<KnowledgeWhere> ariaLabel={tr("web.knowledge.where")} value={where} onChange={setChosen}
        options={[{ value: "project", label: tr("web.knowledge.where_project") }, { value: "everywhere", label: tr("web.knowledge.where_everywhere") }]} />}
      <MenuButton className="button sbtn" label={tr("web.knowledge.add")} disabled={adding}
        items={choices.map(({ label, icon, run }) => ({ label, icon: <Icon name={icon} size={14} />, onSelect: run }))}>
        <Icon name="plus" size={14} />{tr("web.knowledge.add")}
      </MenuButton>
    </div>
    <p className="hint">{tr(`web.knowledge.where_${where}_hint`)}</p>
    <input ref={picker} className="file-input" type="file" multiple accept={ACCEPTED} tabIndex={-1} aria-hidden="true" onChange={(event) => {
      const files = [...event.target.files ?? []].map((file) => ({ name: file.name, file }));
      event.target.value = "";
      void knowledge.upload(where, files);
    }} />
    <div className="knowledge-list">
      {sources.length > 0 && <ul>{sources.map((source) => <KnowledgeSourceRow key={source.id}
        source={source} busy={adding}
        onRefetch={() => { void knowledge.add(where, { url: source.url ?? "" }); }}
        onRemove={() => { void remove(source.id, source.name, source.kind !== "path"); }} />)}</ul>}
      {sources.length > 0 ? <div className="knowledge-drop"><Icon name="up" size={14} />{tr("web.knowledge.drop_more")}</div>
        : <div className="knowledge-drop empty">
          <Icon name="up" size={24} /><strong>{tr("web.knowledge.drop")}</strong><span>{tr("web.knowledge.formats")}</span>
          <div>{choices.map(({ label, run }) => <button key={label} type="button" className="button sbtn" disabled={adding} onClick={run}>{label}</button>)}</div>
        </div>}
    </div>
    <div className="knowledge-foot">
      <span className="hint" role="status">{progress()}</span>
      {sources.length > 0 && <button type="button" className="text-button" disabled={adding || job.running}
        onClick={() => { void rebuild(); }}>{tr("web.knowledge.rebuild")}</button>}
    </div>
    {browsing && <FolderDialog title={tr("web.knowledge.add_folder_title")} help={tr("web.knowledge.folder_help")} action={tr("web.knowledge.add")}
      close={() => setBrowsing(false)} choose={async (path) => { await knowledge.add(where, { path }); }} />}
  </section>;
}
