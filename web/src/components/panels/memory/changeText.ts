import type { useT } from "../../../i18n";
import { label } from "./labels";
import type { Change, ChangeField } from "./types";

type Tr = ReturnType<typeof useT>;
const NAMED: Record<string, string> = {
  tier: "web.memory.tier", kind: "web.memory.kind", status: "web.memory.status", sensitivity: "web.memory.sensitivity",
};

/** One value of a changed field, in words. */
export function fieldValue(tr: Tr, name: string, value: unknown): string {
  if (value === undefined || value === null || value === "") return "—";
  if (typeof value === "boolean") return tr(value ? "web.memory.value.yes" : "web.memory.value.no");
  return NAMED[name] ? label(tr, NAMED[name], String(value)) : String(value);
}

const LONG = new Set(["content", "why", "outcome", "goal", "title", "progress", "next_step"]);
export const isLong = (field: ChangeField) => LONG.has(field.name);

/** Who did what, as one sentence. */
export function changeSentence(tr: Tr, change: Change): string {
  return tr("web.memory.changes.sentence", {
    actor: label(tr, "web.memory.actor", change.actor),
    action: label(tr, "web.memory.action", change.action),
    target: label(tr, "web.memory.target_article", change.target_type),
  });
}
