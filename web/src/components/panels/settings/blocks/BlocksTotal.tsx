import { fixedTokens, LOOKUP, shares } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlocksView } from "../../../../types";

/** What every request holds with the set as it would be if what is in the hand were let go now. */
export function BlocksTotal({ view, next }: { view: BlocksView; next: string[] }) {
  const tr = useT();
  const total = fixedTokens(view, next);
  const difference = total - fixedTokens(view);
  const lookup = (on: string[]) => shares(view, on).some(({ id }) => id === LOOKUP);
  return <div className="blocks-total" aria-live="polite" aria-atomic="true">
    <strong>{tr("web.blocks.total", { count: total.toLocaleString() })}</strong>
    <span>{tr(view.model === "" ? "web.blocks.no_model" : "web.blocks.every_request")}</span>
    {difference !== 0 && <span className="blocks-difference">
      {difference > 0 ? "+" : "−"}{Math.abs(difference).toLocaleString()}
      {lookup(next) !== lookup(view.on) && ` · ${tr("web.blocks.with_lookup", { count: view.lookup.tokens.toLocaleString() })}`}</span>}
  </div>;
}
