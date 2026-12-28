import { api } from "../../../api";
import type { useT } from "../../../i18n";
import { confirmDialog } from "../../ui/dialogs";
import type { MenuEntry } from "../../ui/Menu";
import type { Commitment, RunAction } from "./types";

type Tr = ReturnType<typeof useT>;

export function updateCommitment(projectId: string, item: Commitment, body: Record<string, unknown>, run: RunAction) {
  return run(() => api.updateCommitment(projectId, item.id, body));
}

export async function deleteCommitment(tr: Tr, projectId: string, item: Commitment, run: RunAction) {
  if (!await confirmDialog({ title: tr("web.memory.commitment.delete_confirm"), message: item.content, danger: true })) return;
  await run(() => api.forgetMemory(projectId, item.id));
}

export function commitmentMenu(
  tr: Tr, projectId: string, item: Commitment, run: RunAction, reschedule: () => void,
): MenuEntry[] {
  const set = (status: string) => () => { void updateCommitment(projectId, item, { status }, run); };
  const menu: MenuEntry[] = item.status === "open"
    ? [{ label: tr("web.memory.commitment.reschedule"), onSelect: reschedule }, { label: tr("web.memory.commitment.dismiss"), onSelect: set("dismissed") }]
    : [{ label: tr("web.memory.commitment.reopen"), onSelect: set("open") }];
  menu.push("separator", { label: tr("web.panel.delete"), danger: true, onSelect: () => { void deleteCommitment(tr, projectId, item, run); } });
  return menu;
}
