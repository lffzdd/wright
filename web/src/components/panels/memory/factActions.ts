import { api } from "../../../api";
import type { useT } from "../../../i18n";
import { confirmDialog } from "../../ui/dialogs";
import type { MenuEntry } from "../../ui/Menu";
import type { Fact, RunAction, Tier } from "./types";

type Tr = ReturnType<typeof useT>;

export const saidByUser = (fact: Fact) => fact.origin === "user_stated" || fact.origin === "user_confirmed";

export async function forgetFact(tr: Tr, projectId: string, fact: Fact, run: RunAction) {
  const sure = await confirmDialog({
    title: tr("web.memory.fact.forget_confirm"), message: fact.content, confirmLabel: tr("web.memory.fact.forget"), danger: true,
  });
  if (sure) await run(() => api.forgetMemory(projectId, fact.id));
}

export function confirmFact(projectId: string, fact: Fact, run: RunAction) {
  void run(() => api.confirmFact(projectId, fact.id));
}

/** Whether every request in its scope takes it along. Rules do unless set aside, the rest only when kept at hand. */
export const alwaysTaken = (fact: Fact) => fact.tier === "pinned" || (fact.kind === "rule" && fact.tier === "indexed");

/** What is only known can be kept at hand once the reader said it themselves. */
export const canSwitchUse = (fact: Fact) => fact.kind === "rule" || alwaysTaken(fact) || saidByUser(fact);

export function setAlwaysTaken(projectId: string, fact: Fact, always: boolean, run: RunAction) {
  const [taken, setAside]: [Tier, Tier] = fact.kind === "rule" ? ["indexed", "archived"] : ["pinned", "indexed"];
  const tier = always ? taken : setAside;
  void run(() => api.updateFact(projectId, fact.id, { tier }));
}

export function factMenu(tr: Tr, projectId: string, fact: Fact, run: RunAction): MenuEntry[] {
  const always = alwaysTaken(fact);
  const menu: MenuEntry[] = canSwitchUse(fact) ? [{
    label: tr(`web.memory.use.set_${always ? "relevant" : "always"}`),
    onSelect: () => setAlwaysTaken(projectId, fact, !always, run),
  }] : [];
  if (fact.sensitivity !== "none" || fact.space_id.startsWith("repo:")) {
    menu.push({
      label: tr(`web.memory.fact.${fact.shareable ? "keep_private" : "allow_share"}`),
      onSelect: () => { void run(() => api.updateFact(projectId, fact.id, { shareable: !fact.shareable })); },
    });
  }
  menu.push("separator", { label: tr("web.memory.fact.forget"), danger: true, onSelect: () => { void forgetFact(tr, projectId, fact, run); } });
  return menu;
}
