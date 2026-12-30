import { useT } from "../../i18n";
import { formatTokens } from "../../numbers";
import type { ContextBreakdown, ContextItem } from "../../types";
import type { MenuEntry } from "../ui/Menu";

/** What a request takes along, by the reason it is there. The first to name a category or an item in it owns that. */
const KINDS: Array<{ id: string; categories: string[]; item?: string; named?: boolean }> = [
  { id: "talk", categories: ["user", "attachments", "assistant", "reasoning", "tool_calls"] },
  { id: "found", categories: ["tool_output", "mcp_output", "subagent_output"] },
  { id: "tools", categories: ["tool_schemas", "mcp_schemas"] },
  { id: "project", categories: ["system_prompt"], item: "system_project" },
  { id: "basics", categories: ["system_prompt"] },
  { id: "rules", categories: ["memory"], named: true },
  { id: "rules", categories: ["recalled_memory"], item: "reply_defaults", named: true },
  { id: "recalled", categories: ["recalled_memory"], named: true },
  { id: "skills", categories: ["skills"] },
  { id: "skills_read", categories: ["loaded_skills"], named: true },
  { id: "state", categories: ["plan", "reminders"] },
];
/** Named at most; the list of all is one click away. */
const NAMES = 3;

export type Carried = { id: string; tokens: number; names: string[] };

const namesOf = (item: ContextItem) => item.names ?? (item.key ? [] : [item.label]);

/** The kinds that are in the request, largest first. */
export function carriedBy(breakdown: ContextBreakdown): Carried[] {
  const { categories: listed = [], recalled } = breakdown;
  const known = listed.some(({ id, tokens }) => id === recalled?.id && tokens > 0);
  const categories = recalled && !known ? [...listed.filter(({ id }) => id !== recalled.id), recalled] : listed;
  const claimed = new Set<ContextItem>();
  const left = new Map(categories.map(({ id, tokens }) => [id, tokens]));
  const found = new Map<string, Carried>();
  for (const { id, categories: ids, item, named } of KINDS) {
    const kind = found.get(id) ?? { id, tokens: 0, names: [] };
    for (const category of categories.filter((one) => ids.includes(one.id))) {
      const own = (category.items ?? []).filter((one) => !claimed.has(one) && (!item || one.key === item));
      own.forEach((one) => claimed.add(one));
      const open = left.get(category.id) ?? 0;
      const taken = item ? Math.min(open, own.reduce((sum, one) => sum + one.tokens, 0)) : open;
      left.set(category.id, open - taken);
      kind.tokens += taken;
      if (named) kind.names = [...new Set([...kind.names, ...own.flatMap(namesOf)])];
    }
    found.set(id, kind);
  }
  return [...found.values()].filter(({ tokens }) => tokens > 0).sort((a, b) => b.tokens - a.tokens);
}

/** The rows of the card at the ring: what came along, why, and how much each takes. */
export function useCarried(breakdown: ContextBreakdown, onDetails?: () => void): () => MenuEntry[] {
  const tr = useT();
  return () => {
    const rows = carriedBy(breakdown).map(({ id, tokens, names }): MenuEntry => {
      const why = tr(`web.carried.${id}.why`);
      const more = names.length > NAMES ? tr("web.carried.more", { count: names.length - NAMES }) : "";
      const listed = names.slice(0, NAMES).map((name) => tr("web.carried.name", { name })).join("");
      return {
        label: tr(`web.carried.${id}`), hint: `${why}${listed}${more}`,
        end: <span className="menu-time">{formatTokens(tokens)}</span>,
      };
    });
    const folded = breakdown.folded?.count ? [{ section: tr("web.carried.folded", {
      count: breakdown.folded.count, tokens: formatTokens(breakdown.folded.tokens),
    }) }] : [];
    const details: MenuEntry[] = onDetails ? ["separator", { label: tr("web.carried.details"), onSelect: onDetails }] : [];
    return [...rows, ...folded, ...details];
  };
}
