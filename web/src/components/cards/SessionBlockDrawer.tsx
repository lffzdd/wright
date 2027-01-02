import { api } from "../../api";
import { withSearch } from "../../blocks";
import { useT } from "../../i18n";
import type { BlocksView } from "../../types";
import { BlockHead, BlockInside } from "../panels/settings/blocks/BlockInside";
import { useLoaded } from "../panels/settings/blocks/useLoaded";
import { useBrickWords } from "../works/workBricks";
import { Drawer } from "../ui/Drawer";

/** What a block named in a conversation is, and whether the conversation has it now. It is changed on the board. */
export function SessionBlockDrawer({ id, sessionId, projectId, onChange, onClose }: {
  id: string; sessionId: string; projectId: string | null;
  /** Opens the board of the conversation. */
  onChange?: () => void;
  onClose: () => void;
}) {
  const tr = useT();
  const { name, about } = useBrickWords()(id);
  const { value, error } = useLoaded(sessionId, () => api.sessionBlocks(sessionId).then(
    (view) => ({ view, on: view.on as string[] | null }),
    // One that is closed has none. To look something up is no reason to open it.
    async () => ({ view: await api.blocks(projectId), on: null }),
  ));
  const view: BlocksView | null = value && { ...value.view, blocks: withSearch(value.view) };
  const footer = <>
    {value?.on && <span className="block-here">{tr(value.on.includes(id) ? "web.offer.here" : "web.offer.not_here")}</span>}
    {onChange && <button type="button" className="button" onClick={() => { onClose(); onChange(); }}>
      {tr("web.offer.change_here")}</button>}</>;
  return <Drawer title={name} head={view && <BlockHead id={id} view={view} />} onClose={onClose} className="block-drawer"
    footer={value?.on || onChange ? footer : undefined}>
    <p>{about}</p>
    {view ? <BlockInside id={id} view={view} projectId={projectId} model={view.model} />
      : <p className="hint" role={error ? "alert" : "status"}>{error || tr("web.panel.loading")}</p>}
  </Drawer>;
}
