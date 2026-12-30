import { api } from "../../../api";
import type { useT } from "../../../i18n";
import { confirmDialog } from "../../ui/dialogs";
import type { MenuEntry } from "../../ui/Menu";
import type { Matter, MatterStatus, RunAction } from "./types";

type Tr = ReturnType<typeof useT>;

export function setMatterStatus(projectId: string, matter: Matter, status: MatterStatus, run: RunAction) {
  void run(() => api.updateMatter(projectId, matter.id, { status }));
}

export async function forgetMatter(tr: Tr, projectId: string, matter: Matter, run: RunAction) {
  const sure = await confirmDialog({
    title: tr("web.memory.fact.forget_confirm"), message: matter.title, confirmLabel: tr("web.memory.fact.forget"), danger: true,
  });
  if (sure) await run(() => api.forgetMemory(projectId, matter.id));
}

export function matterMenu(tr: Tr, projectId: string, matter: Matter, run: RunAction): MenuEntry[] {
  return [
    ...(matter.status === "open"
      ? [{ label: tr("web.memory.matter.put_away"), onSelect: () => setMatterStatus(projectId, matter, "put_away", run) }] : []),
    { label: tr("web.memory.fact.forget"), danger: true, onSelect: () => { void forgetMatter(tr, projectId, matter, run); } },
  ];
}
