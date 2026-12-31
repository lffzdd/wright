import type { CSSProperties } from "react";
import { GROUPS, LOOKUP, shares, shortTokens } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlocksView } from "../../../../types";
import { useBrickWords } from "../../../works/workBricks";

/** What every request holds, as one bar: a part for each block, and below it the sum of each kind. */
export function UsageBar({ view, next, lit, instructions, onOpen, onPoint }: {
  view: BlocksView;
  /** The set as it would be if the brick were let go now. */
  next: string[];
  lit: string;
  /** Whether they have a brick to open. */
  instructions: boolean;
  onOpen: (id: string) => void;
  onPoint: (id: string) => void;
}) {
  const tr = useT();
  const words = useBrickWords();
  const parts = shares(view, next);
  const now = new Set(shares(view).map(({ id }) => id));
  const sums = new Map<string, number>();
  for (const { group, tokens } of parts) sums.set(group, (sums.get(group) ?? 0) + tokens);
  return <div className="usage">
    <div className="usage-bar" role="group" aria-label={tr("web.blocks.usage")}>
      {parts.map(({ id, group, tokens }) => {
        const text = `${words(id).name} · ${tr("web.blocks.tokens", { count: tokens.toLocaleString() })}`;
        const shared = {
          "data-group": group, "data-share": id, "data-tip": text, style: { "--tokens": tokens } as CSSProperties,
          className: `usage-part${now.has(id) ? "" : " coming"}${id === lit ? " lit" : ""}`,
        };
        // It belongs to no brick or card, so it has no details.
        if ([LOOKUP, "offer"].includes(id) || (id === "instructions" && !instructions)) return <span key={id} {...shared} role="img" aria-label={text} />;
        return <button key={id} type="button" {...shared} aria-label={text} aria-haspopup="dialog"
          onClick={() => onOpen(id)} onPointerEnter={() => onPoint(id)} onPointerLeave={() => onPoint("")} />;
      })}
    </div>
    <ul className="usage-kinds">
      {GROUPS.filter((group) => sums.has(group)).map((group) => <li key={group} data-group={group}>
        {tr(`web.blocks.group.${group}`)} {shortTokens(sums.get(group) ?? 0)}</li>)}
    </ul>
  </div>;
}
