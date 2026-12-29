import { useRef, useState } from "react";
import { useT } from "../../../i18n";
import type { KnowledgeWhere } from "../../../types";
import { FolderDialog } from "../../session/FolderDialog";
import { promptDialog } from "../../ui/dialogs";
import { Icon } from "../../ui/Icon";
import { MenuButton } from "../../ui/Menu";
import type { Knowledge } from "./useKnowledge";

const ACCEPTED = ".pdf,.docx,.docm,.md,.markdown,.mdx,.rst,.txt,.html,.htm,.csv,.json,.yaml,.yml,text/*";

/** Adding files, a folder or a page: the ways to, a menu of them, and the parts they need somewhere on the page. */
export function useAddKnowledge(knowledge: Knowledge, where: KnowledgeWhere) {
  const tr = useT();
  const [browsing, setBrowsing] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const addPage = async () => {
    const url = await promptDialog({
      title: tr("web.knowledge.add_page_title"), message: tr("web.knowledge.add_page_hint"), placeholder: "https://",
      confirmLabel: tr("web.knowledge.add"),
    });
    if (url?.trim()) await knowledge.add(where, { url: url.trim() });
  };
  const choices = [
    { label: tr("web.knowledge.choose_files"), icon: "file" as const, run: () => picker.current?.click() },
    { label: tr("web.knowledge.choose_folder"), icon: "folder" as const, run: () => setBrowsing(true) },
    { label: tr("web.knowledge.add_page"), icon: "globe" as const, run: () => { void addPage(); } },
  ];
  const menu = <MenuButton className="button sbtn" label={tr("web.knowledge.add")} disabled={Boolean(knowledge.adding)}
    items={choices.map(({ label, icon, run }) => ({ label, icon: <Icon name={icon} size={14} />, onSelect: run }))}>
    <Icon name="plus" size={14} />{tr("web.knowledge.add")}
  </MenuButton>;
  const pick = (input: HTMLInputElement) => {
    const files = [...input.files ?? []].map((file) => ({ name: file.name, file }));
    input.value = "";
    void knowledge.upload(where, files);
  };
  const parts = <>
    <input ref={picker} className="file-input" type="file" multiple accept={ACCEPTED} tabIndex={-1} aria-hidden="true"
      onChange={(event) => pick(event.target)} />
    {browsing && <FolderDialog title={tr("web.knowledge.add_folder_title")} help={tr("web.knowledge.folder_help")}
      action={tr("web.knowledge.add")} close={() => setBrowsing(false)}
      choose={async (path) => { await knowledge.add(where, { path }); }} />}
  </>;
  return { choices, menu, parts };
}
