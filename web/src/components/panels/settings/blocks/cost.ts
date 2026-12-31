import { shortTokens, toolsOff } from "../../../../blocks";
import type { BlockView } from "../../../../types";

type Tr = (key: string, values?: Record<string, string | number>) => string;

/** The number, or why there is none. */
export function costText(block: BlockView, tr: Tr): string | null {
  if (block.needs) return tr(`web.blocks.needs.${block.needs}`);
  if (block.unmeasured) return null;
  if (block.files && !block.files.length) return tr("web.blocks.files_none");
  if (!block.tokens && block.tools.length) return tr("web.blocks.on_demand");
  const off = toolsOff(block.tools);
  const cost = tr("web.blocks.tokens", { count: shortTokens(block.tokens) });
  return off ? `${tr("web.blocks.tools_off", { count: off })} · ${cost}` : cost;
}
