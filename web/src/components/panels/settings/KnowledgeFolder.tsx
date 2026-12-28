import { useState } from "react";
import { CaretDown, CaretRight } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import type { KnowledgeFilesView, KnowledgeSourceView, KnowledgeWhere } from "../../../types";
import { Icon } from "../../ui/Icon";
import { SearchBox } from "../../ui/SearchBox";
import { SubPage } from "../../ui/SubPage";
import { Tabs } from "../capability";
import { leftOut, listing, sizeText } from "./knowledgeFiles";
import { useKnowledgeFiles } from "./useKnowledgeFiles";

const PAGE = 20;
const FOUND = 100;

/** What one folder of the knowledge base brings in, and what it could not. */
export function KnowledgeFolder({ projectId, where, source, busy, onReload, onRemove, onBack }: {
  projectId: string | null; where: KnowledgeWhere; source: KnowledgeSourceView; busy: boolean;
  onReload: () => void; onRemove: () => void; onBack: () => void;
}) {
  const tr = useT();
  const { files, error } = useKnowledgeFiles(projectId, where, source);
  const [tab, setTab] = useState<"in" | "out">("in");
  const [folder, setFolder] = useState("");
  const parts = folder ? folder.split("/") : [];
  const working = busy || source.state === "working";
  const open = (path: string) => { setTab("in"); setFolder(path); };
  // Every folder above the open one, starting with the source itself.
  const above = parts.map((_, index) => ({
    label: index ? parts[index - 1] : source.name,
    onClick: () => open(parts.slice(0, index).join("/")),
  }));
  return <SubPage name={parts[parts.length - 1] ?? source.name}
    trail={[{ label: tr("web.knowledge.sources"), onClick: onBack }, ...above]}
    actions={<>
      <button type="button" className="button" disabled={working} onClick={onReload}>
        {tr(working ? "web.knowledge.state.working" : "web.knowledge.reload")}</button>
      <button type="button" className="button" disabled={busy} onClick={onRemove}>{tr("web.knowledge.remove")}</button>
    </>}>
    {error && <p className="settings-problem" role="alert">{error}</p>}
    {!folder && <Tabs label={source.name} value={tab} onChange={setTab} tabs={[
      { value: "in", label: tr("web.knowledge.in"), count: files?.documents.length ?? source.documents },
      { value: "out", label: tr("web.knowledge.out"), count: files?.skipped.length ?? source.skipped_count },
    ]} />}
    {files && (tab === "in" ? <Documents documents={files.documents} folder={folder} name={parts[parts.length - 1] ?? source.name}
      onOpen={open} /> : <LeftOut skipped={files.skipped} />)}
  </SubPage>;
}

function Documents({ documents, folder, name, onOpen }: {
  documents: KnowledgeFilesView["documents"]; folder: string; name: string; onOpen: (folder: string) => void;
}) {
  const tr = useT();
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();
  const below = folder ? documents.filter(({ path }) => path.startsWith(`${folder}/`)) : documents;
  if (!below.length) return <p className="hint">{tr("web.knowledge.in_none")}</p>;
  const here = listing(documents, folder);
  const relative = below.map(({ path, size }) => ({ name: path.slice(folder ? folder.length + 1 : 0), size }));
  const found = needle ? relative.filter(({ name: path }) => path.toLowerCase().includes(needle)) : [];
  const rows = needle ? found.slice(0, FOUND) : here.files;
  return <div className="knowledge-files">
    <SearchBox label={tr("web.knowledge.find_in", { name })} value={query} onChange={setQuery} />
    {rows.length + here.folders.length > 0 && <ul>
      {!needle && here.folders.map((item) => <li key={item.name}>
        <button type="button" onClick={() => { setQuery(""); onOpen(folder ? `${folder}/${item.name}` : item.name); }}>
          <Icon name="folder" size={16} /><b>{item.name}</b><small>{tr("web.knowledge.folder", { count: item.count })}</small>
          <CaretRight size={13} aria-hidden="true" />
        </button>
      </li>)}
      {rows.map((item) => <li key={item.name} className="knowledge-file">
        <Icon name="file" size={16} /><b title={item.name}>{item.name}</b><small>{sizeText(item.size)}</small>
      </li>)}
    </ul>}
    {needle && !found.length && <p className="hint">{tr("web.knowledge.no_hits")}</p>}
    {found.length > FOUND && <p className="hint">{tr("web.knowledge.found_first", { shown: FOUND, count: found.length })}</p>}
  </div>;
}

function LeftOut({ skipped }: { skipped: KnowledgeFilesView["skipped"] }) {
  const tr = useT();
  const groups = leftOut(skipped);
  if (!groups.length) return <p className="hint">{tr("web.knowledge.out_none")}</p>;
  return <div className="knowledge-files">
    {groups.map((group, index) => <LeftOutGroup key={group.reason} {...group} initiallyOpen={index === 0} />)}
  </div>;
}

function LeftOutGroup({ reason, paths, initiallyOpen }: { reason: string; paths: string[]; initiallyOpen: boolean }) {
  const tr = useT();
  const [open, setOpen] = useState(initiallyOpen);
  const [shown, setShown] = useState(PAGE);
  const left = paths.length - shown;
  return <section>
    <button type="button" className="fold-head" aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? <CaretDown size={12} /> : <CaretRight size={12} />}{tr(`web.knowledge.reason.${reason}`)}
      <span className="fold-count">{paths.length}</span>
    </button>
    {open && <ul>{paths.slice(0, shown).map((path) => {
      const name = path.split("/").at(-1);
      return <li key={path} className="knowledge-file" title={path}>
        <Icon name="file" size={16} /><b>{name}</b><small>{path.slice(0, -(name?.length ?? 0) - 1)}</small>
      </li>;
    })}</ul>}
    {open && left > 0 && <button type="button" className="text-button" onClick={() => setShown(shown + PAGE)}>
      {tr("web.show_more", { count: Math.min(left, PAGE) })}</button>}
  </section>;
}
