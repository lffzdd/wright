import { StatusGlyph } from "../cards/toolHead";
import type { SubagentTone } from "./subagentText";

const GLYPHS: Partial<Record<SubagentTone, string>> = { running: "running", ok: "done", failed: "error" };

/** How a subagent stands, as a mark: the tool cards' own, or a dot for states they do not have. */
export function SubagentGlyph({ tone }: { tone: SubagentTone }) {
  const glyph = GLYPHS[tone];
  return <span className="subagent-glyph" aria-hidden="true">
    {glyph ? <StatusGlyph status={glyph} /> : <i />}
  </span>;
}
