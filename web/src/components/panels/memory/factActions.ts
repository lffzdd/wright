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

export function setTier(projectId: string, fact: Fact, tier: Tier, run: RunAction) {
  void run(() => api.updateFact(projectId, fact.id, { tier }));
}

/** The ways a fact can reach the agent from here. Only what the user said can be always on. */
export function tierChoices(fact: Fact): Tier[] {
  const tiers: Tier[] = saidByUser(fact) ? ["pinned", "indexed", "archived"] : ["indexed", "archived"];
  return tiers.includes(fact.tier) ? tiers : [fact.tier, ...tiers];
}

const TIER_ACTIONS: Record<Tier, string> = { pinned: "pin", indexed: "index", archived: "archive" };

export function factMenu(tr: Tr, projectId: string, fact: Fact, run: RunAction): MenuEntry[] {
  const menu: MenuEntry[] = tierChoices(fact).filter((tier) => tier !== fact.tier).map((tier) => ({
    label: tr(`web.memory.fact.${TIER_ACTIONS[tier]}`), onSelect: () => setTier(projectId, fact, tier, run),
  }));
  if (fact.sensitivity !== "none" || fact.space_id.startsWith("repo:")) {
    menu.push({
      label: tr(`web.memory.fact.${fact.shareable ? "keep_private" : "allow_share"}`),
      onSelect: () => { void run(() => api.updateFact(projectId, fact.id, { shareable: !fact.shareable })); },
    });
  }
  menu.push("separator", { label: tr("web.memory.fact.forget"), danger: true, onSelect: () => { void forgetFact(tr, projectId, fact, run); } });
  return menu;
}
